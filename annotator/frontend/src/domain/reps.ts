import type { Repetition } from "../types";

export function deriveTimes(start: number, end: number) {
  return { start_time: start, end_time: end, midpoint: (start + end) / 2, duration: end - start };
}

/** Sort reps by time and renumber 1..n (the backend does the same on save). */
export function withDerivedReps(reps: Repetition[]): Repetition[] {
  return [...reps]
    .sort((a, b) => a.start_time - b.start_time || a.end_time - b.end_time)
    .map((r, i) => ({ ...r, repetition_id: i + 1, ...deriveTimes(r.start_time, r.end_time) }));
}

export function createRep(start: number, end: number): Repetition {
  return { repetition_id: 0, quality: "good", notes: "", ...deriveTimes(start, end) };
}

export function clampTime(time: number, duration: number): number {
  if (!Number.isFinite(time)) return 0;
  return duration > 0 ? Math.min(Math.max(0, time), duration) : Math.max(0, time);
}

export const frameDuration = (fps: number) => (fps > 0 ? 1 / fps : 1 / 30);
export const snapToFrame = (time: number, fps: number) => (fps > 0 ? Math.round(time * fps) / fps : time);

export const QUALITY_LABELS = { good: "Full", partial: "Partial", failed: "Failed" } as const;

/** Only full reps count towards a set's rep count. */
export const isCounted = (r: Repetition) => r.quality === "good";
export const countReps = (reps: Repetition[]) => reps.filter(isCounted).length;
