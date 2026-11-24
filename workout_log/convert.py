"""Human annotation file (data/annotations/<session>.json) -> PROJECT.md §5.2 workout log.

Works on plain dicts so it can be used without the annotator's pydantic models. The annotator's
export (annotator/backend/app/storage.py) calls this function, so ground truth exported from the UI
and ground truth read by the scorer are always the same.
"""

from __future__ import annotations

from typing import Any

LABELS = ("exercising", "setup", "rest")
# Equipment loaded with plates on a bar. Mirrors BAR_LOADED in the annotator (backend and frontend).
BAR_LOADED = ("barbell", "ez_bar", "smith_machine")
FULL_REP = "good"  # only full reps count; "partial" / "failed" are kept but not counted


def is_annotation(doc: dict[str, Any]) -> bool:
    """True for an annotator file, False for a §5.2 workout log."""
    return "repetitions" in doc and any("start_time" in s for s in doc.get("segments", []))


def annotation_to_log(ann: dict[str, Any]) -> dict[str, Any]:
    segments = sorted(ann.get("segments", []), key=lambda s: s["start_time"])
    repetitions = sorted(ann.get("repetitions", []), key=lambda r: (r["start_time"], r["end_time"]))

    sets_out: list[dict[str, Any]] = []
    per_exercise: dict[str, int] = {}
    set_id_by_segment: dict[int, str] = {}
    for seg in segments:
        if seg["label"] != "exercising":
            continue
        # A rep belongs to the exercising segment that contains its midpoint.
        reps = [
            r for r in repetitions
            if seg["start_time"] <= (r["start_time"] + r["end_time"]) / 2 < seg["end_time"]
        ]
        info = seg.get("set") or {}
        set_id = f"s{len(sets_out) + 1}"
        set_id_by_segment[seg["segment_id"]] = set_id

        exercise = None if (not info or info.get("exercise_unknown")) else (info.get("exercise_type") or None)
        index = None
        if exercise:
            per_exercise[exercise] = per_exercise.get(exercise, 0) + 1
            index = per_exercise[exercise]

        weight = None
        if info and not info.get("weight_unknown") and info.get("weight") is not None:
            weight = {"value": info["weight"], "unit": info.get("weight_unit") or "lb"}
            # Barbell sets are scored on plates per side: the bar's weight usually isn't visible.
            if info.get("equipment") in BAR_LOADED and info.get("bar_weight") is not None:
                weight["bar"] = info["bar_weight"]
                weight["per_side"] = (info["weight"] - info["bar_weight"]) / 2

        counted = [r for r in reps if r.get("quality", FULL_REP) == FULL_REP]
        sets_out.append({
            "set_id": set_id,
            "exercise": exercise,
            "exercise_type_id": None if exercise is None else info.get("exercise_type_id"),
            "equipment": (info.get("equipment") or None) if info else None,
            "weight": weight,
            "reps": None if info.get("reps_unknown") else len(counted),  # full reps only; None = can't tell
            "reps_not_counted": len(reps) - len(counted),  # partial / failed
            "repetitions": [
                {
                    "start": r["start_time"],
                    "end": r["end_time"],
                    "quality": r.get("quality", FULL_REP),
                    "counted": r.get("quality", FULL_REP) == FULL_REP,
                }
                for r in reps
            ],
            "set_index_within_exercise": index,
            "start": seg["start_time"],
            "end": seg["end_time"],
            "notes": info.get("notes", "") if info else "",
        })

    def total(label: str) -> float:
        return round(sum(s["end_time"] - s["start_time"] for s in segments if s["label"] == label), 3)

    return {
        "schema_version": 1,
        "session_id": ann["session_id"],
        "source": "human",
        "annotation_status": ann.get("annotation_status"),
        "segments": [
            {
                "start": s["start_time"],
                "end": s["end_time"],
                "label": s["label"],
                **({"set_id": set_id_by_segment[s["segment_id"]]} if s["segment_id"] in set_id_by_segment else {}),
                **({"notes": s["notes"]} if s.get("notes") else {}),
            }
            for s in segments
        ],
        "sets": sets_out,
        "summary": {
            "total_duration_s": ann.get("duration_seconds"),
            "total_exercising_s": total("exercising"),
            "total_setup_s": total("setup"),
            "total_rest_s": total("rest"),
            "exercises": list(dict.fromkeys(s["exercise"] for s in sets_out if s["exercise"])),
            "total_sets": len(sets_out),
            "total_reps": sum(s["reps"] or 0 for s in sets_out),
        },
    }


def as_log(doc: dict[str, Any]) -> dict[str, Any]:
    """Accept either an annotator file or a workout log; always return a workout log."""
    return annotation_to_log(doc) if is_annotation(doc) else doc
