import { SHORTCUTS } from "../hooks/useShortcuts";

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
