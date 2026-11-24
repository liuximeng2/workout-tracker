import type { ExerciseType, RepQuality, Repetition, Segment, SegmentLabel, SetInfo } from "../types";
import { formatClock, formatDuration, parseTimestamp } from "../domain/format";
import { isBarLoaded, LABEL_META, platesPerSide } from "../domain/segments";
import { countReps, QUALITY_LABELS } from "../domain/reps";
import { ExerciseSelect } from "./ExerciseSelect";

const EQUIPMENT: Array<[string, string]> = [
  ["dumbbell", "Dumbbell"], ["barbell", "Barbell"], ["ez_bar", "EZ bar"], ["cable", "Cable"],
  ["machine", "Machine"], ["smith_machine", "Smith machine"], ["kettlebell", "Kettlebell"],
  ["bodyweight", "Bodyweight"], ["band", "Band"], ["other", "Other"],
];

type Props = {
  segment: Segment;
  segmentIndex: number;
  segmentCount: number;
  setNumber: number | null;
  reps: Repetition[];
  exerciseTypes: ExerciseType[];
  selectedRepId: number | null;
  onPatchSet: (patch: Partial<SetInfo>) => void;
  onNotes: (notes: string) => void;
  onMoveStart: (time: number) => void;
  onMoveEnd: (time: number) => void;
  onLabel: (label: SegmentLabel) => void;
  onSeek: (time: number) => void;
  onSelectRep: (id: number) => void;
  onUpdateRep: (id: number, patch: Partial<Repetition>) => void;
  onDeleteRep: (id: number) => void;
  onCreateType: (label: string) => Promise<ExerciseType>;
};

export function SetPanel(p: Props) {
  const { segment, setNumber } = p;
  const info = segment.set;
  return (
    <section className="panel current-panel">
      <div className="section-head">
        <h2>{setNumber != null ? `Set ${setNumber}` : "Current segment"}</h2>
        <span className="muted small">segment {p.segmentIndex + 1} of {p.segmentCount}</span>
      </div>

      <div className="segment-head">
        <span className={`label-pill seg-${segment.label}`}>{LABEL_META[segment.label].name}</span>
        <div className="time-pair">
          <TimeField value={segment.start_time} disabled={p.segmentIndex === 0} onCommit={p.onMoveStart} title="Start (edit to move the boundary)" />
          <span className="muted">→</span>
          <TimeField value={segment.end_time} disabled={p.segmentIndex === p.segmentCount - 1} onCommit={p.onMoveEnd} title="End (edit to move the boundary)" />
          <span className="muted small">{formatDuration(segment.end_time - segment.start_time)}</span>
        </div>
      </div>

      {info ? (
        <SetForm {...p} info={info} />
      ) : (
        <>
          <p className="muted small">{LABEL_META[segment.label].hint}.</p>
          <label className="field">
            <span>Note <em className="muted">(optional)</em></span>
            <input
              value={segment.notes}
              placeholder={segment.label === "rest" ? "e.g. water break, phone, walking to rack" : "e.g. loading plates"}
              onChange={(e) => p.onNotes(e.target.value)}
            />
          </label>
          <p className="tip">
            Tip: when a set starts, press <kbd>E</kbd> at the first rep's movement.
          </p>
        </>
      )}
    </section>
  );
}

function SetForm(p: Props & { info: SetInfo }) {
  const { info, reps } = p;
  const exerciseDone = info.exercise_unknown || !!info.exercise_type;
  const barLoaded = isBarLoaded(info.equipment);
  const perSide = platesPerSide(info);
  const weightDone = info.weight_unknown || ((info.weight ?? 0) > 0 && (!barLoaded || (info.bar_weight ?? 0) > 0));
  const counted = countReps(reps);
  const notCounted = reps.length - counted;
  const repsDone = !!info.reps_unknown || counted > 0;
  const weightHint =
    info.equipment === "dumbbell" || info.equipment === "kettlebell"
      ? "Weight of ONE dumbbell (assume both are the same)."
      : info.equipment === "barbell" || info.equipment === "ez_bar" || info.equipment === "smith_machine"
        ? "Total = bar + plates. Also enter the empty bar's weight: barbell sets are scored on plates per side."
        : info.equipment === "machine" || info.equipment === "cable"
          ? "The stack / pin setting."
          : "Dumbbells: one dumbbell. Barbell: bar + plates. Machine: stack setting.";
  return (
    <div className="set-form">
      <Step done={exerciseDone} title="Exercise">
        <div className="row">
          <ExerciseSelect
            types={p.exerciseTypes}
            valueId={info.exercise_type_id}
            disabled={info.exercise_unknown}
            onChange={(t) => p.onPatchSet({ exercise_type: t?.name ?? null, exercise_type_id: t?.id ?? null })}
            onCreate={p.onCreateType}
          />
          <Unknown checked={info.exercise_unknown} onChange={(v) => p.onPatchSet({ exercise_unknown: v })} />
        </div>
      </Step>

      <Step done={!!info.equipment} title="Equipment" optional>
        <div className="chip-row">
          {EQUIPMENT.map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={`chip ${info.equipment === value ? "on" : ""}`}
              onClick={() => p.onPatchSet({ equipment: info.equipment === value ? "" : value })}
            >
              {label}
            </button>
          ))}
        </div>
      </Step>

      <Step done={weightDone} title="Weight (lb)">
        <div className="row">
          <input
            className="weight-input"
            type="number"
            min={0}
            step={0.5}
            inputMode="decimal"
            placeholder="e.g. 25"
            disabled={info.weight_unknown}
            value={info.weight ?? ""}
            onChange={(e) => p.onPatchSet({ weight: e.target.value === "" ? null : Number(e.target.value), weight_unit: "lb" })}
          />
          <span className="muted">lb</span>
          <Unknown checked={info.weight_unknown} onChange={(v) => p.onPatchSet({ weight_unknown: v })} />
        </div>
        {barLoaded && (
          <div className="row">
            <span className="muted">Bar</span>
            <input
              className="weight-input"
              type="number"
              min={0}
              step={0.5}
              inputMode="decimal"
              placeholder="e.g. 45"
              value={info.bar_weight ?? ""}
              onChange={(e) => p.onPatchSet({ bar_weight: e.target.value === "" ? null : Number(e.target.value) })}
            />
            <span className="muted">lb{perSide != null ? ` · ${perSide} lb plates per side` : ""}</span>
          </div>
        )}
        <p className="muted small">{weightHint}</p>
      </Step>

      <Step done={repsDone} title={info.reps_unknown ? "Reps: unknown" : `Reps: ${counted}${notCounted ? ` (+${notCounted} not counted)` : ""}`}>
        <div className="row">
          <Unknown checked={!!info.reps_unknown} onChange={(v) => p.onPatchSet({ reps_unknown: v })} />
          {info.reps_unknown && <span className="muted small">The video doesn't show the reps well enough to count them.</span>}
        </div>
        {!info.reps_unknown && <RepTable {...p} />}
      </Step>

      <label className="field">
        <span>Set note <em className="muted">(optional)</em></span>
        <input value={info.notes} placeholder="e.g. last two reps assisted" onChange={(e) => p.onPatchSet({ notes: e.target.value })} />
      </label>
    </div>
  );
}

function Step({ done, title, optional, children }: { done: boolean; title: string; optional?: boolean; children: React.ReactNode }) {
  return (
    <div className={`step ${done ? "done" : optional ? "optional" : "todo"}`}>
      <div className="step-head">
        <span className="step-icon" aria-hidden>{done ? "✓" : optional ? "○" : "!"}</span>
        <span className="step-title">{title}</span>
        {optional && !done && <span className="muted small">optional</span>}
      </div>
      {children}
    </div>
  );
}

function Unknown({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="unknown-toggle" title="Tick when the video really doesn't show it. That's better than guessing.">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> Unknown
    </label>
  );
}

function RepTable(p: Props) {
  if (!p.reps.length) {
    return (
      <p className="tip">
        Play the set and press <kbd>A</kbd> as each rep starts (pressing <kbd>A</kbd> again ends the previous rep), then <kbd>D</kbd> when the last rep ends.
      </p>
    );
  }
  return (
    <div className="rep-table-wrap">
      <table className="rep-table">
        <thead>
          <tr><th>#</th><th>Start</th><th>End</th><th>Dur</th><th>Kind</th><th /></tr>
        </thead>
        <tbody>
          {p.reps.map((rep, i) => (
            <tr
              key={rep.repetition_id}
              className={rep.repetition_id === p.selectedRepId ? "selected" : ""}
              onClick={() => {
                p.onSelectRep(rep.repetition_id);
                p.onSeek(rep.start_time);
              }}
            >
              <td>{i + 1}</td>
              <td><TimeField value={rep.start_time} onCommit={(t) => p.onUpdateRep(rep.repetition_id, { start_time: t })} /></td>
              <td><TimeField value={rep.end_time} onCommit={(t) => p.onUpdateRep(rep.repetition_id, { end_time: t })} /></td>
              <td className="muted">{rep.duration.toFixed(1)}s</td>
              <td>
                <select
                  value={rep.quality}
                  onClick={(e) => e.stopPropagation()}
                  onChange={(e) => p.onUpdateRep(rep.repetition_id, { quality: e.target.value as RepQuality })}
                >
                  {(Object.keys(QUALITY_LABELS) as RepQuality[]).map((q) => (
                    <option key={q} value={q}>{QUALITY_LABELS[q]}</option>
                  ))}
                </select>
              </td>
              <td>
                <button
                  type="button"
                  className="icon-x"
                  title="Delete rep"
                  onClick={(e) => {
                    e.stopPropagation();
                    p.onDeleteRep(rep.repetition_id);
                  }}
                >
                  ×
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small rep-rule">Only <b>Full</b> reps count. One-arm / one-leg: left + right together = 1 rep.</p>
    </div>
  );
}

export function TimeField({ value, onCommit, disabled, title }: { value: number; onCommit: (t: number) => void; disabled?: boolean; title?: string }) {
  return (
    <input
      className="time-input"
      title={title}
      disabled={disabled}
      defaultValue={formatClock(value)}
      key={value}
      onClick={(e) => e.stopPropagation()}
      onBlur={(e) => {
        const parsed = parseTimestamp(e.target.value);
        if (parsed == null || Math.abs(parsed - value) < 1e-4) {
          e.target.value = formatClock(value);
          return;
        }
        onCommit(parsed);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") (e.target as HTMLInputElement).blur();
      }}
    />
  );
}
