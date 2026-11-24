import type { AnnotationStatus, ExerciseType, ValidationResult } from "../types";
import type { SetView } from "../domain/segments";
import { formatShort } from "../domain/format";
import { countReps } from "../domain/reps";

type ChecklistProps = {
  validation: ValidationResult;
  status: AnnotationStatus;
  onJump: (time: number) => void;
  onComplete: () => void;
  onReopen: () => void;
};

export function Checklist({ validation, status, onJump, onComplete, onReopen }: ChecklistProps) {
  const errors = validation.issues.filter((i) => i.level === "error");
  const warnings = validation.issues.filter((i) => i.level === "warning");
  return (
    <section className="panel">
      <div className="section-head">
        <h2>Checklist</h2>
        {errors.length > 0 ? (
          <span className="count-pill err">{errors.length} to fix</span>
        ) : (
          <span className="count-pill ok">ready</span>
        )}
      </div>
      {validation.issues.length === 0 && <p className="ok-note">✓ Nothing to fix.</p>}
      <ul className="issue-list">
        {[...errors, ...warnings].map((issue, i) => (
          <li key={`${issue.code}-${i}`}>
            <button
              type="button"
              className={`issue ${issue.level}`}
              disabled={issue.time == null}
              onClick={() => issue.time != null && onJump(issue.time)}
              title={issue.time != null ? "Jump there" : undefined}
            >
              <span className="issue-icon">{issue.level === "error" ? "●" : "▲"}</span>
              <span>{issue.message}</span>
            </button>
          </li>
        ))}
      </ul>
      {errors.length > 0 && <p className="muted small">Press <kbd>N</kbd> to jump to the next item.</p>}
      {status === "complete" ? (
        <div className="complete-row">
          <span className="ok-note">✓ Marked complete</span>
          <button type="button" onClick={onReopen}>Reopen</button>
        </div>
      ) : (
        <button type="button" className="primary-btn" disabled={!validation.ok} onClick={onComplete}>
          {validation.ok ? "Mark session complete" : "Fix the items above to finish"}
        </button>
      )}
    </section>
  );
}

type SetsListProps = {
  sets: SetView[];
  exerciseTypes: ExerciseType[];
  currentSegmentId: number | null;
  onJump: (time: number) => void;
};

export function SetsList({ sets, exerciseTypes, currentSegmentId, onJump }: SetsListProps) {
  return (
    <section className="panel">
      <div className="section-head">
        <h2>All sets</h2>
        <span className="count-pill">{sets.length}</span>
      </div>
      {sets.length === 0 ? (
        <p className="muted small">No sets yet.</p>
      ) : (
        <ul className="sets-list">
          {sets.map((s) => {
            const info = s.segment.set;
            const name = info?.exercise_unknown
              ? "Unknown exercise"
              : exerciseTypes.find((t) => t.id === info?.exercise_type_id)?.display_name ?? null;
            const weight = info?.weight_unknown ? "? wt" : info?.weight ? `${info.weight} ${info.weight_unit}` : null;
            const reps = info?.reps_unknown ? "?" : countReps(s.reps);
            const complete = !!name && !!weight && (reps === "?" || reps > 0);
            return (
              <li key={s.segment.segment_id}>
                <button
                  type="button"
                  className={`set-row ${s.segment.segment_id === currentSegmentId ? "current" : ""}`}
                  onClick={() => onJump(s.segment.start_time + 0.001)}
                >
                  <span className={`set-status ${complete ? "ok" : "todo"}`}>{complete ? "✓" : "!"}</span>
                  <span className="set-num">{s.setNumber}</span>
                  <span className="set-name">{name ?? <em className="missing">exercise?</em>}</span>
                  <span className="set-detail">
                    {weight ?? <em className="missing">weight?</em>} × {reps}
                  </span>
                  <span className="set-time muted">{formatShort(s.segment.start_time)}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
