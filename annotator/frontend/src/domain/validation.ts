// Live checklist shown in the UI. Mirrors backend/app/validation.py (which gates "Mark complete").
import type { SessionAnnotation, ValidationIssue, ValidationResult } from "../types";
import { formatShort } from "./format";
import { isBarLoaded } from "./segments";

const EPS = 1e-3;

export function validateAnnotation(a: SessionAnnotation, pendingRepStart: number | null): ValidationResult {
  const issues: ValidationIssue[] = [];
  const add = (level: ValidationIssue["level"], code: string, message: string, time: number | null = null) =>
    issues.push({ level, code, message, time });
  const segs = [...a.segments].sort((x, y) => x.start_time - y.start_time);

  if (pendingRepStart != null) {
    add("error", "pending_rep", `A rep started at ${formatShort(pendingRepStart)} is still open. Press D to end it or Esc to cancel.`, pendingRepStart);
  }

  if (!segs.length) add("error", "no_segments", "The timeline has no segments.");
  else {
    if (Math.abs(segs[0].start_time) > EPS || Math.abs(segs[segs.length - 1].end_time - a.duration_seconds) > EPS) {
      add("error", "timeline_not_covered", "Segments must cover the whole session.");
    }
    for (let i = 0; i + 1 < segs.length; i++) {
      if (Math.abs(segs[i].end_time - segs[i + 1].start_time) > EPS) {
        add("error", "gap_or_overlap", `Gap or overlap at ${formatShort(segs[i].end_time)}.`, segs[i].end_time);
      }
    }
  }

  const exercising = segs.filter((s) => s.label === "exercising");
  if (!exercising.length) add("error", "no_sets", "No sets labeled yet. Press E where a set starts.");

  exercising.forEach((seg, i) => {
    const at = seg.start_time;
    const name = `Set ${i + 1} (${formatShort(at)})`;
    const info = seg.set;
    if (!info) {
      add("error", "set_missing_info", `${name}: set details missing.`, at);
      return;
    }
    if (!info.exercise_unknown && !info.exercise_type) add("error", "set_missing_exercise", `${name}: choose the exercise, or tick Unknown.`, at);
    if (!info.weight_unknown && !(info.weight && info.weight > 0)) add("error", "set_missing_weight", `${name}: enter the weight, or tick Unknown.`, at);
    if (isBarLoaded(info.equipment) && !info.weight_unknown) {
      const bar = info.bar_weight ?? 0;
      if (!(bar > 0)) add("error", "set_missing_bar_weight", `${name}: enter the empty bar's weight.`, at);
      else if (info.weight && bar > info.weight) add("error", "bar_heavier_than_total", `${name}: the bar weighs more than the total.`, at);
    }
    if (!info.equipment) add("warning", "set_missing_equipment", `${name}: equipment not chosen.`, at);
    const reps = a.repetitions.filter((r) => r.midpoint >= seg.start_time && r.midpoint < seg.end_time);
    if (info.reps_unknown) {
      if (reps.length) add("warning", "reps_unknown_but_marked", `${name}: reps are ticked Unknown but some are marked.`, at);
    } else if (!reps.some((r) => r.quality === "good")) {
      add("error", "set_no_reps", `${name}: no full reps marked yet (A at each rep start, D at the end), or tick Unknown.`, at);
    }
    if (seg.end_time - seg.start_time < 2) add("warning", "short_set", `${name}: shorter than 2 s. Is that right?`, at);
  });

  for (const r of a.repetitions) {
    if (!(r.start_time < r.end_time)) add("error", "rep_start_not_before_end", `Rep ${r.repetition_id}: start must be before end.`, r.start_time);
    const owner = segs.find((s) => r.midpoint >= s.start_time && r.midpoint < s.end_time);
    if (!owner || owner.label !== "exercising") {
      add("error", "rep_outside_set", `Rep ${r.repetition_id} (${formatShort(r.start_time)}) is not inside a set.`, r.start_time);
    } else if (r.start_time < owner.start_time - EPS || r.end_time > owner.end_time + EPS) {
      add("warning", "rep_crosses_boundary", `Rep ${r.repetition_id} (${formatShort(r.start_time)}) sticks out of its set.`, r.start_time);
    }
  }

  const reps = [...a.repetitions].sort((x, y) => x.start_time - y.start_time);
  for (let i = 0; i + 1 < reps.length; i++) {
    if (reps[i + 1].start_time < reps[i].end_time - EPS) {
      add("warning", "rep_overlap", `Reps ${reps[i].repetition_id} and ${reps[i + 1].repetition_id} overlap.`, reps[i + 1].start_time);
    }
  }

  issues.sort((x, y) => (x.level === y.level ? (x.time ?? -1) - (y.time ?? -1) : x.level === "error" ? -1 : 1));
  return { ok: issues.every((i) => i.level !== "error"), issues };
}
