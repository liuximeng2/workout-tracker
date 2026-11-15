import { useState } from "react";
import { SHORTCUTS } from "../hooks/useShortcuts";

const NAME_RE = /^[A-Za-z0-9_-]{1,64}$/;

export function NameDialog({ initial, known, onSubmit, onCancel }: { initial: string; known: string[]; onSubmit: (name: string) => void; onCancel?: () => void }) {
  const [name, setName] = useState(initial);
  const valid = NAME_RE.test(name);
  return (
    <div className="modal-backdrop">
      <form
        className="modal"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid) onSubmit(name);
        }}
      >
        <h2>Who's annotating?</h2>
        <p className="muted">Your name is stored with your labels, so two people can annotate the same session independently.</p>
        <input autoFocus value={name} placeholder="e.g. alex" onChange={(e) => setName(e.target.value.trim())} />
        {!valid && name && <p className="err-text small">Letters, digits, _ or - only.</p>}
        {known.length > 0 && (
          <div className="chip-row">
            <span className="muted small">Existing:</span>
            {known.map((k) => (
              <button key={k} type="button" className="chip" onClick={() => setName(k)}>{k}</button>
            ))}
          </div>
        )}
        <div className="modal-actions">
          {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}
          <button type="submit" className="primary-btn" disabled={!valid}>Start annotating</button>
        </div>
      </form>
    </div>
  );
}

export function ShortcutsModal({ onClose }: { onClose: () => void }) {
  const groups = [...new Set(SHORTCUTS.map((s) => s.group))];
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal wide" onClick={(e) => e.stopPropagation()}>
        <h2>Keyboard shortcuts</h2>
        <div className="shortcut-grid">
          {groups.map((g) => (
            <div key={g}>
              <h3>{g}</h3>
              <dl className="shortcut-list">
                {SHORTCUTS.filter((s) => s.group === g).map((s) => (
                  <div key={s.action}>
                    <dt>{s.keys.map((k) => <kbd key={k}>{k}</kbd>)}</dt>
                    <dd>{s.action}</dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </div>
        <div className="modal-actions">
          <button type="button" className="primary-btn" autoFocus onClick={onClose}>Got it</button>
        </div>
      </div>
    </div>
  );
}

export type Toast = { id: number; text: string; kind: "info" | "error"; action?: { label: string; run: () => void } };

export function Toasts({ toasts, onDismiss }: { toasts: Toast[]; onDismiss: (id: number) => void }) {
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`}>
          <span>{t.text}</span>
          {t.action && (
            <button
              type="button"
              onClick={() => {
                t.action!.run();
                onDismiss(t.id);
              }}
            >
              {t.action.label}
            </button>
          )}
          <button type="button" className="icon-x" aria-label="Dismiss" onClick={() => onDismiss(t.id)}>×</button>
        </div>
      ))}
    </div>
  );
}
