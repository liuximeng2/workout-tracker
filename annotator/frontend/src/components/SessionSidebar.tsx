import type { SessionSummary } from "../types";
import { formatDate, formatShort } from "../domain/format";

const STATUS = { unannotated: "Not started", in_progress: "In progress", complete: "Complete" } as const;

type Props = {
  sessions: SessionSummary[];
  currentId: string | null;
  annotator: string;
  onSelect: (id: string) => void;
  onChangeAnnotator: () => void;
};

export function SessionSidebar({ sessions, currentId, annotator, onSelect, onChangeAnnotator }: Props) {
  const done = sessions.filter((s) => s.annotation_status === "complete").length;
  return (
    <aside className="sidebar left-sidebar">
      <div className="annotator-card">
        <span className="muted small">Annotating as</span>
        <div className="annotator-row">
          <strong>{annotator}</strong>
          <button type="button" className="link-btn" onClick={onChangeAnnotator}>change</button>
        </div>
      </div>

      <div className="section-head">
        <h2>Sessions</h2>
        <span className="muted small">{done} / {sessions.length} complete</span>
      </div>
      <ul className="session-list">
        {sessions.map((s) => {
          const progress = s.annotation_status === "complete" ? 1 : Math.min(1, s.labeled_until / Math.max(1, s.duration_seconds));
          return (
            <li key={s.session_id}>
              <button
                type="button"
                className={`session-card ${s.session_id === currentId ? "active" : ""}`}
                onClick={() => onSelect(s.session_id)}
              >
                <div className="session-top">
                  <strong>{s.session_id.replace("_", " ")}</strong>
                  <span className={`status-pill status-${s.annotation_status}`}>{STATUS[s.annotation_status]}</span>
                </div>
                <div className="muted small">
                  {formatDate(s.start_utc)} · {formatShort(s.duration_seconds)} · {s.clips.length} clips
                </div>
                <div className="progress" title={`Labeled up to ${formatShort(s.labeled_until)}`}>
                  <span style={{ width: `${progress * 100}%` }} />
                </div>
                <div className="muted small">
                  {s.set_count} set{s.set_count === 1 ? "" : "s"} · {s.rep_count} rep{s.rep_count === 1 ? "" : "s"}
                  {!s.media_available && <span className="warn-text"> · video missing</span>}
                </div>
              </button>
            </li>
          );
        })}
      </ul>

      <div className="how-to">
        <h2>How it works</h2>
        <ol>
          <li>Play at 2× (press <kbd>5</kbd>) until a set starts.</li>
          <li>Press <kbd>E</kbd> at the first rep, <kbd>R</kbd> or <kbd>S</kbd> when the set ends.</li>
          <li>Inside the set, press <kbd>A</kbd> at each rep start and <kbd>D</kbd> after the last rep.</li>
          <li>Fill in exercise, equipment and total weight on the right.</li>
          <li>Work through the checklist, then mark the session complete.</li>
        </ol>
        <p className="muted small">Everything saves automatically.</p>
      </div>
    </aside>
  );
}
