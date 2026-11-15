import type { SegmentLabel } from "../types";
import { LABEL_META, LABELS } from "../domain/segments";

type Props = {
  currentLabel: SegmentLabel | null;
  inSet: boolean;
  repOpen: boolean;
  onLabel: (label: SegmentLabel) => void;
  onRepStart: () => void;
  onRepEnd: () => void;
  onRemoveBoundary: () => void;
};

/** Every keyboard action also has a button, so the tool works without memorising shortcuts. */
export function ActionBar({ currentLabel, inSet, repOpen, onLabel, onRepStart, onRepEnd, onRemoveBoundary }: Props) {
  return (
    <section className="action-bar" aria-label="Labeling actions">
      <div className="action-group">
        <span className="action-title">From the playhead on, it's…</span>
        <div className="action-buttons">
          {LABELS.map((label) => (
            <button
              key={label}
              type="button"
              className={`label-btn seg-${label} ${currentLabel === label ? "current" : ""}`}
              title={LABEL_META[label].hint}
              onClick={() => onLabel(label)}
            >
              {LABEL_META[label].name} <kbd>{LABEL_META[label].key}</kbd>
            </button>
          ))}
          <button type="button" className="ghost-btn" title="Merge the two segments around the nearest boundary" onClick={onRemoveBoundary}>
            Remove boundary <kbd>X</kbd>
          </button>
        </div>
      </div>
      <div className="action-group">
        <span className="action-title">Reps {inSet ? "" : <em className="muted">(inside a set only)</em>}</span>
        <div className="action-buttons">
          <button type="button" className="rep-btn" disabled={!inSet && !repOpen} onClick={onRepStart} title="Mark where a rep starts. Pressing it again ends the previous rep and starts the next.">
            {repOpen ? "Next rep" : "Rep start"} <kbd>A</kbd>
          </button>
          <button type="button" className="rep-btn" disabled={!repOpen} onClick={onRepEnd} title="Mark where the open rep ends">
            Rep end <kbd>D</kbd>
          </button>
        </div>
      </div>
    </section>
  );
}
