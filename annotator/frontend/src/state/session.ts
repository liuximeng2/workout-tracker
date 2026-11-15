import type { Repetition, Segment, SessionAnnotation, SetInfo } from "../types";
import { clampTime, createRep, deriveTimes, withDerivedReps } from "../domain/reps";

export type SessionState = {
  annotation: SessionAnnotation;
  pendingRepStart: number | null;
  selectedRepId: number | null;
};

export type SessionAction =
  | { type: "hydrate"; annotation: SessionAnnotation }
  | { type: "setSegments"; segments: Segment[] }
  | { type: "patchSegment"; id: number; patch: Partial<Pick<Segment, "notes">> }
  | { type: "patchSet"; id: number; patch: Partial<SetInfo> }
  | { type: "patchAnnotation"; patch: Partial<Pick<SessionAnnotation, "notes">> }
  | { type: "markRepStart"; time: number }
  | { type: "markRepEnd"; time: number }
  | { type: "cancelPending" }
  | { type: "selectRep"; id: number | null }
  | { type: "updateRep"; id: number; patch: Partial<Repetition> }
  | { type: "deleteRep"; id: number };

const MIN_REP = 0.1;

/** Any edit to a completed session puts it back to "in progress". */
function touched(a: SessionAnnotation): SessionAnnotation {
  return a.annotation_status === "complete" ? { ...a, annotation_status: "in_progress" } : a;
}

function addRep(state: SessionState, start: number, end: number): { annotation: SessionAnnotation; id: number | null } {
  const reps = withDerivedReps([...state.annotation.repetitions, createRep(start, end)]);
  const created = reps.find((r) => r.start_time === start && r.end_time === end);
  return { annotation: touched({ ...state.annotation, repetitions: reps }), id: created?.repetition_id ?? null };
}

function apply(state: SessionState, action: SessionAction): SessionState {
  const a = state.annotation;
  switch (action.type) {
    case "hydrate":
      return {
        annotation: { ...action.annotation, repetitions: withDerivedReps(action.annotation.repetitions) },
        pendingRepStart: null,
        selectedRepId: null,
      };
    case "setSegments":
      return { ...state, annotation: touched({ ...a, segments: action.segments }) };
    case "patchSegment":
      return {
        ...state,
        annotation: touched({
          ...a,
          segments: a.segments.map((s) => (s.segment_id === action.id ? { ...s, ...action.patch } : s)),
        }),
      };
    case "patchSet":
      return {
        ...state,
        annotation: touched({
          ...a,
          segments: a.segments.map((s) =>
            s.segment_id === action.id && s.set ? { ...s, set: { ...s.set, ...action.patch } } : s,
          ),
        }),
      };
    case "patchAnnotation":
      return { ...state, annotation: touched({ ...a, ...action.patch }) };
    case "markRepStart": {
      const time = clampTime(action.time, a.duration_seconds);
      // Pressing A while a rep is open closes it here and starts the next one, so continuous
      // reps can be marked with one key press per rep.
      if (state.pendingRepStart != null && time - state.pendingRepStart >= MIN_REP) {
        const { annotation, id } = addRep(state, state.pendingRepStart, time);
        return { annotation, pendingRepStart: time, selectedRepId: id };
      }
      return { ...state, pendingRepStart: time };
    }
    case "markRepEnd": {
      if (state.pendingRepStart == null) return state;
      const end = clampTime(action.time, a.duration_seconds);
      if (end - state.pendingRepStart < MIN_REP) return state;
      const { annotation, id } = addRep(state, state.pendingRepStart, end);
      return { annotation, pendingRepStart: null, selectedRepId: id };
    }
    case "cancelPending":
      return { ...state, pendingRepStart: null };
    case "selectRep":
      return { ...state, selectedRepId: action.id };
    case "updateRep": {
      const old = a.repetitions.find((r) => r.repetition_id === action.id);
      if (!old) return state;
      const merged = { ...old, ...action.patch };
      const updated = { ...merged, ...deriveTimes(merged.start_time, merged.end_time) };
      const reps = withDerivedReps(a.repetitions.map((r) => (r.repetition_id === action.id ? updated : r)));
      const selected = reps.find((r) => r.start_time === updated.start_time && r.end_time === updated.end_time);
      return {
        ...state,
        annotation: touched({ ...a, repetitions: reps }),
        selectedRepId: state.selectedRepId === action.id ? selected?.repetition_id ?? null : state.selectedRepId,
      };
    }
    case "deleteRep":
      return {
        ...state,
        annotation: touched({
          ...a,
          repetitions: withDerivedReps(a.repetitions.filter((r) => r.repetition_id !== action.id)),
        }),
        selectedRepId: state.selectedRepId === action.id ? null : state.selectedRepId,
      };
    default:
      return state;
  }
}

// ---- undo / redo (same approach as the reference annotator) ----

export type HistoryState = { past: SessionState[]; present: SessionState; future: SessionState[] };
export type HistoryAction = SessionAction | { type: "undo" } | { type: "redo" };

const NOT_UNDOABLE = new Set<SessionAction["type"]>(["hydrate", "selectRep"]);

export function createHistory(annotation: SessionAnnotation): HistoryState {
  return { past: [], present: apply({ annotation, pendingRepStart: null, selectedRepId: null }, { type: "hydrate", annotation }), future: [] };
}

export function reduceHistory(history: HistoryState, action: HistoryAction): HistoryState {
  if (action.type === "undo") {
    const previous = history.past[history.past.length - 1];
    if (!previous) return history;
    return { past: history.past.slice(0, -1), present: previous, future: [history.present, ...history.future] };
  }
  if (action.type === "redo") {
    const next = history.future[0];
    if (!next) return history;
    return { past: [...history.past, history.present], present: next, future: history.future.slice(1) };
  }
  if (action.type === "hydrate") return createHistory(action.annotation);
  const present = apply(history.present, action);
  if (present === history.present) return history;
  if (NOT_UNDOABLE.has(action.type)) return { ...history, present };
  const same =
    present.annotation === history.present.annotation && present.pendingRepStart === history.present.pendingRepStart;
  if (same) return { ...history, present };
  return { past: [...history.past, history.present].slice(-200), present, future: [] };
}
