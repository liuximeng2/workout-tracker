from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import ANNOTATIONS_DIR, NAME_RE, TAXONOMY_PATH, TOOL_VERSION, ensure_data_dirs
from .models import BAR_LOADED, ExerciseType, Repetition, Segment, SessionAnnotation, Taxonomy

SEED_EXERCISES = [
    # chest
    "Barbell Bench Press", "Incline Barbell Bench Press", "Dumbbell Bench Press",
    "Incline Dumbbell Bench Press", "Dumbbell Fly", "Cable Fly", "Chest Press Machine", "Pec Deck",
    "Push-up", "Dip",
    # legs
    "Barbell Squat", "Goblet Squat", "Leg Press", "Hack Squat", "Lunge", "Bulgarian Split Squat",
    "Leg Extension", "Leg Curl", "Romanian Deadlift", "Deadlift", "Hip Thrust", "Calf Raise",
    # back
    "Pull-up", "Lat Pulldown", "Seated Cable Row", "Barbell Row", "Dumbbell Row", "T-Bar Row",
    "Face Pull",
    # shoulders
    "Overhead Press", "Dumbbell Shoulder Press", "Shoulder Press Machine", "Lateral Raise",
    "Rear Delt Fly",
    # arms
    "Barbell Curl", "Dumbbell Curl", "Hammer Curl", "Preacher Curl", "Cable Curl",
    "Tricep Pushdown", "Overhead Tricep Extension", "Skull Crusher",
    # core
    "Plank", "Crunch", "Cable Crunch", "Hanging Leg Raise",
]

FILE_RE = re.compile(r"^([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+)\.json$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)  # a crash never leaves a half-written annotation


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.strip().lower()).strip("_") or "other"


def default_taxonomy() -> Taxonomy:
    return Taxonomy(
        exercise_types=[
            ExerciseType(id=i, name=_slug(label), display_name=label)
            for i, label in enumerate(SEED_EXERCISES, start=1)
        ]
    )


def empty_annotation(session_id: str, annotator_id: str, duration: float, fps: float) -> SessionAnnotation:
    now = _now()
    return SessionAnnotation(
        tool_version=TOOL_VERSION,
        session_id=session_id,
        annotator_id=annotator_id,
        duration_seconds=duration,
        fps=fps,
        segments=[Segment(segment_id=1, label="rest", start_time=0.0, end_time=duration)],
        created_at=now,
        updated_at=now,
    )


def sets_with_reps(annotation: SessionAnnotation) -> list[tuple[Segment, list[Repetition]]]:
    """Exercising segments in time order, each with the reps whose midpoint falls inside it."""
    out = []
    for seg in sorted(annotation.segments, key=lambda s: s.start_time):
        if seg.label != "exercising":
            continue
        reps = [r for r in annotation.repetitions if seg.start_time <= r.midpoint < seg.end_time]
        out.append((seg, reps))
    return out


def finalize_annotation(annotation: SessionAnnotation) -> SessionAnnotation:
    """Normalize derived fields before saving (same idea as the reference annotator)."""
    reps = sorted(annotation.repetitions, key=lambda r: (r.start_time, r.end_time))
    numbered = [
        r.model_copy(update={
            "repetition_id": i,
            "midpoint": (r.start_time + r.end_time) / 2.0,
            "duration": r.end_time - r.start_time,
        })
        for i, r in enumerate(reps, start=1)
    ]
    segments = sorted(annotation.segments, key=lambda s: s.start_time)
    has_work = bool(
        numbered
        or any(s.label != "rest" for s in segments)
        or any(s.notes.strip() for s in segments)
        or annotation.notes.strip()
    )
    status = annotation.annotation_status
    if status != "complete":
        status = "in_progress" if has_work else "unannotated"
    return annotation.model_copy(update={
        "tool_version": TOOL_VERSION,
        "segments": segments,
        "repetitions": numbered,
        "annotation_status": status,
        "updated_at": _now(),
    })


class JsonFileStore:
    """One JSON file per (session, annotator) in data/annotations/. Swap for a database later."""

    def __init__(self) -> None:
        ensure_data_dirs()
        if not TAXONOMY_PATH.exists():
            self.save_taxonomy(default_taxonomy())

    # ---- taxonomy ----
    def load_taxonomy(self) -> Taxonomy:
        if not TAXONOMY_PATH.exists():
            return default_taxonomy()
        return Taxonomy.model_validate_json(TAXONOMY_PATH.read_text(encoding="utf-8"))

    def save_taxonomy(self, taxonomy: Taxonomy) -> Taxonomy:
        _atomic_write(TAXONOMY_PATH, taxonomy.model_dump_json(indent=2))
        return taxonomy

    def add_exercise_type(self, display_name: str) -> ExerciseType:
        taxonomy = self.load_taxonomy()
        name = _slug(display_name)
        for existing in taxonomy.exercise_types:
            if existing.name == name or existing.display_name.lower() == display_name.strip().lower():
                return existing
        next_id = max((t.id for t in taxonomy.exercise_types), default=0) + 1
        created = ExerciseType(id=next_id, name=name, display_name=display_name.strip())
        taxonomy.exercise_types.append(created)
        self.save_taxonomy(taxonomy)
        return created

    # ---- annotations ----
    def path(self, session_id: str, annotator_id: str) -> Path:
        if not (NAME_RE.match(session_id) and NAME_RE.match(annotator_id)):
            raise ValueError("bad session id or annotator name")
        return ANNOTATIONS_DIR / f"{session_id}.{annotator_id}.json"

    def load(self, session_id: str, annotator_id: str) -> SessionAnnotation | None:
        path = self.path(session_id, annotator_id)
        if not path.exists():
            return None
        return SessionAnnotation.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, annotation: SessionAnnotation) -> SessionAnnotation:
        annotation = finalize_annotation(annotation)
        _atomic_write(self.path(annotation.session_id, annotation.annotator_id), annotation.model_dump_json(indent=2))
        return annotation

    def annotators(self) -> list[str]:
        names = {m.group(2) for p in ANNOTATIONS_DIR.glob("*.json") if (m := FILE_RE.match(p.name))}
        return sorted(names)


# ---- exports -------------------------------------------------------------------------------


def to_workout_log(annotation: SessionAnnotation) -> dict[str, Any]:
    """The PROJECT.md §5.2 workout log: the format agents produce and the scorer reads."""
    sets_out = []
    per_exercise: dict[str, int] = {}
    set_id_by_segment: dict[int, str] = {}
    for seg, reps in sets_with_reps(annotation):
        info = seg.set
        set_id = f"s{len(sets_out) + 1}"
        set_id_by_segment[seg.segment_id] = set_id
        exercise = None if (info is None or info.exercise_unknown) else info.exercise_type
        index = None
        if exercise:
            per_exercise[exercise] = per_exercise.get(exercise, 0) + 1
            index = per_exercise[exercise]
        weight = None
        if info and not info.weight_unknown and info.weight is not None:
            weight = {"value": info.weight, "unit": info.weight_unit}
            # Barbell sets are scored on plates per side: the bar's weight usually isn't visible.
            if info.equipment in BAR_LOADED and info.bar_weight is not None:
                weight["bar"] = info.bar_weight
                weight["per_side"] = (info.weight - info.bar_weight) / 2
        counted = [r for r in reps if r.quality == "good"]
        sets_out.append({
            "set_id": set_id,
            "exercise": exercise,
            "exercise_type_id": None if exercise is None else info.exercise_type_id,
            "equipment": (info.equipment or None) if info else None,
            "weight": weight,
            "reps": len(counted),  # full reps only
            "reps_not_counted": len(reps) - len(counted),  # partial / failed
            "repetitions": [
                {"start": r.start_time, "end": r.end_time, "quality": r.quality, "counted": r.quality == "good"}
                for r in reps
            ],
            "set_index_within_exercise": index,
            "start": seg.start_time,
            "end": seg.end_time,
            "notes": info.notes if info else "",
        })

    def total(label: str) -> float:
        return round(sum(s.end_time - s.start_time for s in annotation.segments if s.label == label), 3)

    return {
        "schema_version": 1,
        "session_id": annotation.session_id,
        "source": f"human:{annotation.annotator_id}",
        "annotation_status": annotation.annotation_status,
        "segments": [
            {
                "start": s.start_time,
                "end": s.end_time,
                "label": s.label,
                **({"set_id": set_id_by_segment[s.segment_id]} if s.segment_id in set_id_by_segment else {}),
                **({"notes": s.notes} if s.notes else {}),
            }
            for s in sorted(annotation.segments, key=lambda s: s.start_time)
        ],
        "sets": sets_out,
        "summary": {
            "total_duration_s": annotation.duration_seconds,
            "total_exercising_s": total("exercising"),
            "total_setup_s": total("setup"),
            "total_rest_s": total("rest"),
            "exercises": list(dict.fromkeys(s["exercise"] for s in sets_out if s["exercise"])),
            "total_sets": len(sets_out),
            "total_reps": sum(s["reps"] for s in sets_out),
        },
    }


def sets_to_csv(annotations: list[SessionAnnotation]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "session_id", "annotator", "set_id", "exercise", "equipment", "weight", "weight_unit",
        "bar_weight", "per_side", "reps", "reps_not_counted", "start", "end", "duration", "notes",
    ])
    for annotation in annotations:
        for s in to_workout_log(annotation)["sets"]:
            w = s["weight"] or {}
            writer.writerow([
                annotation.session_id, annotation.annotator_id, s["set_id"], s["exercise"] or "",
                s["equipment"] or "", w.get("value", ""), w.get("unit", ""), w.get("bar", ""), w.get("per_side", ""),
                s["reps"], s["reps_not_counted"],
                f"{s['start']:.3f}", f"{s['end']:.3f}", f"{s['end'] - s['start']:.3f}", s["notes"],
            ])
    return buffer.getvalue()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
