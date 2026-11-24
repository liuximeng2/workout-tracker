"""Check a workout log against the JSON Schema and the rules the schema can't express.

Errors make a log invalid. The scorer still scores invalid predictions (so a broken run shows up as a
low score rather than a crash), but it reports the issues next to the metrics.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import jsonschema

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = Path(__file__).resolve().parent / "workout_log.schema.json"
TAXONOMY_PATH = REPO_ROOT / "data" / "annotations" / "exercise_types.json"
EPS = 1e-3


@dataclass(frozen=True)
class Issue:
    level: str  # "error" | "warning"
    code: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.code}: {self.message}"


@cache
def _schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@cache
def vocabulary(path: Path = TAXONOMY_PATH) -> frozenset[str]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return frozenset(t["name"] for t in doc["exercise_types"])


def validate_log(
    log: dict[str, Any],
    duration: float | None = None,
    exercise_vocabulary: frozenset[str] | None = None,
) -> list[Issue]:
    """Return every problem found. `duration` = the session length the timeline must cover."""
    issues: list[Issue] = []
    err = lambda code, msg: issues.append(Issue("error", code, msg))  # noqa: E731
    warn = lambda code, msg: issues.append(Issue("warning", code, msg))  # noqa: E731

    validator = jsonschema.Draft202012Validator(_schema())
    for e in sorted(validator.iter_errors(log), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in e.absolute_path) or "(root)"
        err("schema", f"{where}: {e.message}")
    if issues:
        return issues  # the checks below assume the basic shape is right

    # Timeline: tiles [0, duration] with no gaps or overlaps.
    segs = sorted(log["segments"], key=lambda s: s["start"])
    for s in segs:
        if not s["end"] > s["start"]:
            err("empty_segment", f"segment at {s['start']:.2f}s has end <= start")
    if abs(segs[0]["start"]) > EPS:
        err("timeline_start", f"timeline starts at {segs[0]['start']:.2f}s, not 0")
    if duration is not None and abs(segs[-1]["end"] - duration) > EPS:
        err("timeline_end", f"timeline ends at {segs[-1]['end']:.2f}s, session is {duration:.2f}s")
    for a, b in zip(segs, segs[1:]):
        if b["start"] > a["end"] + EPS:
            err("gap", f"gap {a['end']:.2f}s-{b['start']:.2f}s")
        elif b["start"] < a["end"] - EPS:
            err("overlap", f"overlap {b['start']:.2f}s-{a['end']:.2f}s")

    # Sets <-> exercising segments.
    sets = log["sets"]
    ids = [s["set_id"] for s in sets]
    if len(ids) != len(set(ids)):
        err("duplicate_set_id", "set_id values are not unique")
    linked = {s.get("set_id") for s in segs if s["label"] == "exercising"}
    for s in segs:
        if s["label"] == "exercising" and not s.get("set_id"):
            err("segment_without_set", f"exercising segment at {s['start']:.2f}s has no set_id")
        if s["label"] != "exercising" and s.get("set_id"):
            warn("set_on_non_exercising", f"{s['label']} segment at {s['start']:.2f}s has a set_id")
    by_id = {s["set_id"]: s for s in sets}
    for sid in linked - {None}:
        if sid not in by_id:
            err("unknown_set_id", f"segment points to set_id {sid!r}, which isn't in sets")
    for st in sets:
        if st["set_id"] not in linked:
            warn("set_without_segment", f"set {st['set_id']} isn't linked from any exercising segment")
        if not st["end"] > st["start"]:
            err("empty_set", f"set {st['set_id']} has end <= start")
        seg = next((s for s in segs if s.get("set_id") == st["set_id"]), None)
        if seg and (abs(seg["start"] - st["start"]) > EPS or abs(seg["end"] - st["end"]) > EPS):
            warn("set_times_differ", f"set {st['set_id']} times differ from its segment; the scorer uses the set's")

        # Values.
        vocab = exercise_vocabulary if exercise_vocabulary is not None else vocabulary()
        if st["exercise"] is not None and st["exercise"] not in vocab:
            err("unknown_exercise", f"set {st['set_id']}: {st['exercise']!r} isn't in exercise_types.json")
        w = st["weight"]
        if w is not None and "per_side" not in w and st.get("equipment") in ("barbell", "ez_bar", "smith_machine"):
            warn("bar_loaded_without_per_side",
                 f"set {st['set_id']}: bar-loaded set without per_side; unless bar is given it can't be scored")
    return issues


def is_valid(issues: list[Issue]) -> bool:
    return not any(i.level == "error" for i in issues)
