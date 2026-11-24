"""Server-side validation, run before an annotation can be marked complete.

Mirrors frontend/src/domain/validation.ts (which runs live in the UI); keep the two in sync.
"""

from __future__ import annotations

from .models import BAR_LOADED, SessionAnnotation, ValidationIssue, ValidationResult

EPS = 1e-3


def _clock(t: float) -> str:
    m, s = divmod(max(0.0, t), 60)
    return f"{int(m)}:{s:04.1f}"


def validate_annotation(annotation: SessionAnnotation) -> ValidationResult:
    issues: list[ValidationIssue] = []
    add = lambda level, code, msg, t=None: issues.append(  # noqa: E731
        ValidationIssue(level=level, code=code, message=msg, time=t)
    )
    segs = sorted(annotation.segments, key=lambda s: s.start_time)
    duration = annotation.duration_seconds

    # Timeline must tile [0, duration].
    if not segs:
        add("error", "no_segments", "The timeline has no segments.")
    else:
        if abs(segs[0].start_time) > EPS or abs(segs[-1].end_time - duration) > EPS:
            add("error", "timeline_not_covered", "Segments must cover the whole session.")
        for a, b in zip(segs, segs[1:]):
            if abs(a.end_time - b.start_time) > EPS:
                add("error", "gap_or_overlap", f"Gap or overlap at {_clock(a.end_time)}.", a.end_time)

    exercising = [s for s in segs if s.label == "exercising"]
    if not exercising:
        add("error", "no_sets", "No sets labeled yet.")

    for i, seg in enumerate(exercising, start=1):
        at = seg.start_time
        name = f"Set {i} ({_clock(at)})"
        info = seg.set
        if info is None:
            add("error", "set_missing_info", f"{name}: set details missing.", at)
            continue
        if not info.exercise_unknown and not info.exercise_type:
            add("error", "set_missing_exercise", f"{name}: choose the exercise, or tick Unknown.", at)
        if not info.weight_unknown and not (info.weight and info.weight > 0):
            add("error", "set_missing_weight", f"{name}: enter the weight, or tick Unknown.", at)
        if info.equipment in BAR_LOADED and not info.weight_unknown:
            bar = info.bar_weight or 0
            if not bar > 0:
                add("error", "set_missing_bar_weight", f"{name}: enter the empty bar's weight.", at)
            elif info.weight and bar > info.weight:
                add("error", "bar_heavier_than_total", f"{name}: the bar weighs more than the total.", at)
        if not info.equipment:
            add("warning", "set_missing_equipment", f"{name}: equipment not chosen.", at)
        reps = [r for r in annotation.repetitions if seg.start_time <= r.midpoint < seg.end_time]
        if info.reps_unknown:
            if reps:
                add("warning", "reps_unknown_but_marked", f"{name}: reps are ticked Unknown but some are marked.", at)
        elif not any(r.quality == "good" for r in reps):
            add("error", "set_no_reps", f"{name}: no full reps marked (A at each rep start, D at the end), or tick Unknown.", at)
        if seg.end_time - seg.start_time < 2.0:
            add("warning", "short_set", f"{name}: shorter than 2 s. Is that right?", at)

    for r in annotation.repetitions:
        if not r.start_time < r.end_time:
            add("error", "rep_start_not_before_end", f"Rep at {_clock(r.start_time)}: start must be before end.", r.start_time)
        owner = next((s for s in segs if s.start_time <= r.midpoint < s.end_time), None)
        if owner is None or owner.label != "exercising":
            add("error", "rep_outside_set", f"Rep at {_clock(r.start_time)} is not inside an exercising segment.", r.start_time)
        elif r.start_time < owner.start_time - EPS or r.end_time > owner.end_time + EPS:
            add("warning", "rep_crosses_boundary", f"Rep at {_clock(r.start_time)} sticks out of its set.", r.start_time)

    reps = sorted(annotation.repetitions, key=lambda r: r.start_time)
    for a, b in zip(reps, reps[1:]):
        if b.start_time < a.end_time - EPS:
            add("warning", "rep_overlap", f"Reps at {_clock(a.start_time)} and {_clock(b.start_time)} overlap.", b.start_time)

    return ValidationResult(ok=not any(i.level == "error" for i in issues), issues=issues)
