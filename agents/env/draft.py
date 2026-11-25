"""The agent's draft workout log, built incrementally by tools.

The timeline starts as one `rest` segment over [0, duration] and is *painted*, like in the annotator, so
it can never have gaps or overlaps. Sets own their `exercising` range; other paint can't cover a set.
`to_log()` returns a §5.2 workout log (schema/workout_log.schema.json).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

BAR_LOADED = ("barbell", "ez_bar", "smith_machine")
EQUIPMENT = ("barbell", "ez_bar", "smith_machine", "dumbbell", "kettlebell", "cable", "machine", "bodyweight", "other")
MIN_SET_S = 1.0


class ToolError(Exception):
    """A tool call the agent should fix; the message is shown to the agent."""


@dataclass
class SetEntry:
    set_id: str
    start: float
    end: float
    exercise: str | None = None
    equipment: str | None = None
    weight_lb: float | None = None      # dumbbell (one), machine stack, cable, ...
    per_side_lb: float | None = None    # bar-loaded equipment: plates on one side
    reps: int | None = None

    def weight(self) -> dict[str, Any] | None:
        if self.per_side_lb is not None:
            return {"per_side": self.per_side_lb, "unit": "lb"}
        if self.weight_lb is not None:
            return {"value": self.weight_lb, "unit": "lb"}
        return None

    def describe(self) -> str:
        w = (f"{self.per_side_lb:g} lb per side" if self.per_side_lb is not None
             else f"{self.weight_lb:g} lb" if self.weight_lb is not None else "weight ?")
        return (f"{self.set_id}  {self.start:.1f}-{self.end:.1f}s  {self.exercise or 'exercise ?'} · "
                f"{self.equipment or 'equipment ?'} · {w} · {self.reps if self.reps is not None else '?'} reps")


def _num(name: str, v: Any, lo: float | None = None) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ToolError(f"{name} must be a number or null")
    if lo is not None and v < lo:
        raise ToolError(f"{name} must be >= {lo}")
    return float(v)


class DraftLog:
    def __init__(self, duration: float, vocabulary: frozenset[str]) -> None:
        self.duration = duration
        self.vocabulary = vocabulary
        self.segments: list[list[Any]] = [[0.0, duration, "rest", None]]  # [start, end, label, set_id]
        self.sets: dict[str, SetEntry] = {}
        self._next = 1

    # ---- checks -------------------------------------------------------------------------------

    def _range(self, start: Any, end: Any) -> tuple[float, float]:
        a, b = _num("start", start), _num("end", end)
        if a is None or b is None:
            raise ToolError("start and end are required")
        if a < -0.01 or b > self.duration + 0.01:
            raise ToolError(f"range must lie within 0-{self.duration:.1f}s")
        a, b = max(0.0, a), min(self.duration, b)
        if not b > a:
            raise ToolError("end must be after start")
        return round(a, 3), round(b, 3)

    def _overlapping_sets(self, a: float, b: float, ignore: str | None = None) -> list[str]:
        return [s.set_id for s in self.sets.values() if s.set_id != ignore and a < s.end and b > s.start]

    def _fields(self, f: dict[str, Any], current: SetEntry | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if "exercise" in f:
            ex = f["exercise"]
            if ex is not None and ex not in self.vocabulary:
                raise ToolError(f"exercise {ex!r} is not in the vocabulary; use an exact name from the list or null")
            out["exercise"] = ex
        if "equipment" in f:
            eq = f["equipment"]
            if eq is not None and eq not in EQUIPMENT:
                raise ToolError(f"equipment must be one of {', '.join(EQUIPMENT)}, or null")
            out["equipment"] = eq
        if "weight_lb" in f:
            out["weight_lb"] = _num("weight_lb", f["weight_lb"], 0.0)
        if "per_side_lb" in f:
            out["per_side_lb"] = _num("per_side_lb", f["per_side_lb"], 0.0)
        if "reps" in f:
            r = f["reps"]
            if r is not None and (isinstance(r, bool) or not isinstance(r, int) or r < 0):
                raise ToolError("reps must be a non-negative integer or null")
            out["reps"] = r
        merged = {**({} if current is None else current.__dict__), **out}
        if merged.get("weight_lb") is not None and merged.get("per_side_lb") is not None:
            raise ToolError("give either weight_lb or per_side_lb, not both")
        if merged.get("equipment") in BAR_LOADED and merged.get("weight_lb") is not None:
            raise ToolError("for bar-loaded equipment (barbell, ez_bar, smith_machine) give per_side_lb "
                            "(plates on one side), not weight_lb")
        return out

    # ---- painting -----------------------------------------------------------------------------

    def _paint(self, a: float, b: float, label: str, set_id: str | None = None) -> None:
        out: list[list[Any]] = []
        for s, e, lab, sid in self.segments:
            if e <= a or s >= b:
                out.append([s, e, lab, sid])
                continue
            if s < a:
                out.append([s, a, lab, sid])
            if e > b:
                out.append([b, e, lab, sid])
        out.append([a, b, label, set_id])
        out.sort(key=lambda x: x[0])
        merged: list[list[Any]] = []
        for seg in out:
            if merged and merged[-1][2] == seg[2] and merged[-1][3] is None and seg[3] is None:
                merged[-1][1] = seg[1]
            else:
                merged.append(seg)
        self.segments = merged

    # ---- operations (called by tools) ---------------------------------------------------------

    def add_set(self, start: Any, end: Any, **fields: Any) -> SetEntry:
        a, b = self._range(start, end)
        if b - a < MIN_SET_S:
            raise ToolError(f"a set must be at least {MIN_SET_S:g}s long")
        clash = self._overlapping_sets(a, b)
        if clash:
            raise ToolError(f"overlaps {', '.join(clash)}; update or delete that set first")
        values = self._fields(fields)
        sid = f"s{self._next}"
        self._next += 1
        entry = SetEntry(sid, a, b, **values)
        self.sets[sid] = entry
        self._paint(a, b, "exercising", sid)
        return entry

    def update_set(self, set_id: str, **fields: Any) -> SetEntry:
        entry = self.sets.get(set_id)
        if entry is None:
            raise ToolError(f"no set {set_id!r}")
        a, b = entry.start, entry.end
        if "start" in fields or "end" in fields:
            a, b = self._range(fields.pop("start", entry.start), fields.pop("end", entry.end))
            if b - a < MIN_SET_S:
                raise ToolError(f"a set must be at least {MIN_SET_S:g}s long")
            clash = self._overlapping_sets(a, b, ignore=set_id)
            if clash:
                raise ToolError(f"overlaps {', '.join(clash)}")
        values = self._fields(fields, entry)
        if (a, b) != (entry.start, entry.end):
            self._paint(entry.start, entry.end, "rest")
            entry.start, entry.end = a, b
            self._paint(a, b, "exercising", set_id)
        for k, v in values.items():
            setattr(entry, k, v)
        return entry

    def delete_set(self, set_id: str) -> None:
        entry = self.sets.pop(set_id, None)
        if entry is None:
            raise ToolError(f"no set {set_id!r}")
        self._paint(entry.start, entry.end, "rest")

    def label_range(self, start: Any, end: Any, label: str) -> None:
        if label not in ("setup", "rest"):
            raise ToolError("label must be 'setup' or 'rest' (use add_set for exercising)")
        a, b = self._range(start, end)
        clash = self._overlapping_sets(a, b)
        if clash:
            raise ToolError(f"range overlaps {', '.join(clash)}; sets can only be changed with update_set / delete_set")
        self._paint(a, b, label)

    # ---- views --------------------------------------------------------------------------------

    def table(self) -> str:
        lines = ["Timeline:"]
        for s, e, lab, sid in self.segments:
            lines.append(f"  {s:7.1f}-{e:7.1f}s  {lab}" + (f" ({sid})" if sid else ""))
        lines.append("Sets:" if self.sets else "Sets: none yet")
        for entry in sorted(self.sets.values(), key=lambda x: x.start):
            lines.append("  " + entry.describe())
        return "\n".join(lines)

    def to_log(self, session_id: str, source: str = "agent") -> dict[str, Any]:
        sets = sorted(self.sets.values(), key=lambda x: x.start)
        return {
            "schema_version": 1,
            "session_id": session_id,
            "source": source,
            "segments": [{"start": s, "end": e, "label": lab, **({"set_id": sid} if sid else {})}
                         for s, e, lab, sid in self.segments],
            "sets": [{"set_id": x.set_id, "exercise": x.exercise, "equipment": x.equipment, "weight": x.weight(),
                      "reps": x.reps, "start": x.start, "end": x.end} for x in sets],
        }
