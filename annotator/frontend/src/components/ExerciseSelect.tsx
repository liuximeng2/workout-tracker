import { useEffect, useMemo, useRef, useState } from "react";
import type { ExerciseType } from "../types";

type Props = {
  types: ExerciseType[];
  valueId: number | null;
  disabled?: boolean;
  onChange: (type: ExerciseType | null) => void;
  onCreate: (label: string) => Promise<ExerciseType>;
};

/** Searchable exercise picker (based on the reference annotator's combobox), with keyboard
 *  navigation and one-click "Add …" for exercises that aren't in the list yet. */
export function ExerciseSelect({ types, valueId, disabled, onChange, onCreate }: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const selected = types.find((t) => t.id === valueId) ?? null;

  const filtered = useMemo(() => {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const list = [...types].sort((a, b) => a.display_name.localeCompare(b.display_name));
    if (!words.length) return list;
    return list.filter((t) => words.every((w) => t.display_name.toLowerCase().includes(w) || t.name.includes(w)));
  }, [types, query]);
  const exact = filtered.some((t) => t.display_name.toLowerCase() === query.trim().toLowerCase());
  const canAdd = query.trim().length > 1 && !exact;
  const optionCount = filtered.length + (canAdd ? 1 : 0);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);
  useEffect(() => setActive(0), [query]);

  const close = () => {
    setOpen(false);
    setQuery("");
  };
  const choose = async (index: number) => {
    if (index < filtered.length) onChange(filtered[index]);
    else if (canAdd) onChange(await onCreate(query.trim()));
    close();
  };

  return (
    <div className="combobox" ref={rootRef}>
      <button
        type="button"
        className={`combobox-trigger ${selected ? "" : "placeholder"}`}
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
      >
        <span>{selected ? selected.display_name : "Choose exercise…"}</span>
        <span className="chevron">▾</span>
      </button>
      {open && (
        <div className="combobox-menu">
          <input
            autoFocus
            value={query}
            placeholder="Type to search, e.g. bench"
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActive((a) => Math.min(optionCount - 1, a + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActive((a) => Math.max(0, a - 1));
              } else if (e.key === "Enter") {
                e.preventDefault();
                if (optionCount) void choose(active);
              } else if (e.key === "Escape") {
                e.stopPropagation();
                close();
              }
            }}
          />
          <ul role="listbox">
            {filtered.map((t, i) => (
              <li key={t.id}>
                <button
                  type="button"
                  className={`${t.id === valueId ? "selected" : ""} ${i === active ? "active" : ""}`}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => void choose(i)}
                >
                  {t.display_name}
                </button>
              </li>
            ))}
            {canAdd && (
              <li>
                <button
                  type="button"
                  className={`add-option ${active === filtered.length ? "active" : ""}`}
                  onMouseEnter={() => setActive(filtered.length)}
                  onClick={() => void choose(filtered.length)}
                >
                  + Add “{query.trim()}”
                </button>
              </li>
            )}
            {!optionCount && <li className="empty">Type a name to add a new exercise.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
