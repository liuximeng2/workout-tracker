import type { Repetition, Segment, SegmentLabel, SetInfo } from "../types";

/** Segments are never shorter than this (seconds). */
export const MIN_SEG = 0.2;

export const LABELS: SegmentLabel[] = ["exercising", "setup", "rest"];

export const LABEL_META: Record<SegmentLabel, { name: string; key: string; hint: string }> = {
  exercising: { name: "Exercising", key: "E", hint: "From the first rep to the last rep of a set" },
  setup: { name: "Setup", key: "S", hint: "Handling equipment: picking up weights, loading plates, setting the pin" },
  rest: { name: "Rest", key: "R", hint: "Everything else: resting, walking, phone, water…" },
};

export function emptySet(): SetInfo {
  return {
    exercise_type: null,
    exercise_type_id: null,
    exercise_unknown: false,
    equipment: "",
    weight: null,
    weight_unit: "lb",
    weight_unknown: false,
    bar_weight: null,
    reps_unknown: false,
    notes: "",
  };
}

/** Equipment loaded with plates on a bar. These sets also record the bar's weight. Mirrors backend BAR_LOADED. */
export const BAR_LOADED = ["barbell", "ez_bar", "smith_machine"];
export const isBarLoaded = (equipment: string) => BAR_LOADED.includes(equipment);

/** Plates per side for a bar-loaded set, or null when the weight or the bar weight is missing. */
export function platesPerSide(info: SetInfo): number | null {
  if (!isBarLoaded(info.equipment) || info.weight_unknown || info.weight == null || info.bar_weight == null) return null;
  return (info.weight - info.bar_weight) / 2;
}

export function segmentIndexAt(segments: Segment[], time: number): number {
  for (let i = 0; i < segments.length; i++) if (time < segments[i].end_time) return i;
  return segments.length - 1;
}

const nextId = (segments: Segment[]) => segments.reduce((m, s) => Math.max(m, s.segment_id), 0) + 1;
const round = (t: number) => Math.round(t * 1000) / 1000;

/** Copy of the most recent set before `index`, so consecutive sets of one exercise are quick to fill. */
function inheritedSet(segments: Segment[], index: number): { set: SetInfo; from: number | null } {
  let setNumber = 0;
  let last: SetInfo | null = null;
  for (let i = 0; i < index; i++) {
    if (segments[i].label === "exercising") {
      setNumber++;
      last = segments[i].set;
    }
  }
  if (!last) return { set: emptySet(), from: null };
  return { set: { ...last, notes: "" }, from: setNumber };
}

/** Merge neighbours that share a non-exercising label, drop slivers, pin the ends to [0, duration].
 *  Adjacent exercising segments stay separate: each one is its own set. */
export function normalize(segments: Segment[], duration: number): Segment[] {
  const out: Segment[] = [];
  for (const seg of segments) {
    const prev = out[out.length - 1];
    if (prev && seg.end_time - seg.start_time < MIN_SEG / 2) {
      out[out.length - 1] = { ...prev, end_time: seg.end_time };
      continue;
    }
    if (prev && prev.label === seg.label && seg.label !== "exercising") {
      const notes = [prev.notes, seg.notes].filter(Boolean).join("; ");
      out[out.length - 1] = { ...prev, end_time: seg.end_time, notes };
      continue;
    }
    out.push(seg);
  }
  if (out.length) {
    out[0] = { ...out[0], start_time: 0 };
    out[out.length - 1] = { ...out[out.length - 1], end_time: duration };
  }
  return out;
}

export type LabelResult = { segments: Segment[]; copiedFromSet: number | null } | null;

/** "From the playhead on, this is <label>", up to the end of the segment under the playhead.
 *  A new set copies exercise / equipment / weight from the previous set (reported as copiedFromSet). */
export function labelFrom(segments: Segment[], time: number, label: SegmentLabel, duration: number): LabelResult {
  const i = segmentIndexAt(segments, time);
  const seg = segments[i];
  const next = [...segments];
  let target: number;
  if (time - seg.start_time < MIN_SEG) {
    if (seg.label === label) return null;
    target = i; // relabel the whole current segment
  } else if (seg.end_time - time < MIN_SEG) {
    if (i + 1 >= segments.length || segments[i + 1].label === label) return null;
    target = i + 1; // relabel the next segment
  } else {
    if (seg.label === label && label !== "exercising") return null;
    const t = round(time);
    next[i] = { ...seg, end_time: t };
    next.splice(i + 1, 0, {
      segment_id: nextId(segments),
      label: "rest", // placeholder, relabelled just below
      start_time: t,
      end_time: seg.end_time,
      notes: "",
      set: null,
    });
    target = i + 1;
  }
  let copiedFromSet: number | null = null;
  const current = next[target];
  if (label === "exercising") {
    if (current.label !== "exercising" || !current.set || target !== i) {
      const { set, from } = inheritedSet(next, target);
      next[target] = { ...current, label, set };
      copiedFromSet = from;
    }
  } else {
    next[target] = { ...current, label, set: null };
  }
  return { segments: normalize(next, duration), copiedFromSet };
}

/** Index of the boundary (between segments[i] and segments[i + 1]) nearest to `time`, within maxDist. */
export function nearestBoundary(segments: Segment[], time: number, maxDist: number): number | null {
  let best: number | null = null;
  let bestD = maxDist;
  for (let i = 0; i < segments.length - 1; i++) {
    const d = Math.abs(segments[i].end_time - time);
    if (d <= bestD) {
      best = i;
      bestD = d;
    }
  }
  return best;
}

/** Remove the boundary after segments[index]; the left segment's label wins. */
export function removeBoundary(segments: Segment[], index: number, duration: number): Segment[] {
  const left = segments[index];
  const right = segments[index + 1];
  if (!left || !right) return segments;
  const merged = { ...left, end_time: right.end_time, notes: [left.notes, right.notes].filter(Boolean).join("; ") };
  return normalize([...segments.slice(0, index), merged, ...segments.slice(index + 2)], duration);
}

/** Move the boundary after segments[index] to `time` (clamped so no segment gets too short). */
export function moveBoundary(segments: Segment[], index: number, time: number): Segment[] {
  const left = segments[index];
  const right = segments[index + 1];
  if (!left || !right) return segments;
  const t = round(Math.min(Math.max(time, left.start_time + MIN_SEG), right.end_time - MIN_SEG));
  const next = [...segments];
  next[index] = { ...left, end_time: t };
  next[index + 1] = { ...right, start_time: t };
  return next;
}

export function repsIn(segment: Segment, reps: Repetition[]): Repetition[] {
  return reps.filter((r) => r.midpoint >= segment.start_time && r.midpoint < segment.end_time);
}

export interface SetView {
  segment: Segment;
  index: number; // index in segments
  setNumber: number; // 1-based
  reps: Repetition[];
}

export function setsOf(segments: Segment[], reps: Repetition[]): SetView[] {
  const out: SetView[] = [];
  segments.forEach((segment, index) => {
    if (segment.label === "exercising") {
      out.push({ segment, index, setNumber: out.length + 1, reps: repsIn(segment, reps) });
    }
  });
  return out;
}

export function boundaries(segments: Segment[]): number[] {
  return segments.slice(0, -1).map((s) => s.end_time);
}
