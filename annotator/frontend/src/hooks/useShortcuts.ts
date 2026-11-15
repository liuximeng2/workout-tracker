import { useEffect, useRef } from "react";
import type { SegmentLabel } from "../types";

export type ShortcutHandlers = {
  playPause: () => void;
  frame: (dir: number) => void;
  jump: (seconds: number) => void;
  speed: (index: number) => void;
  label: (label: SegmentLabel) => void;
  repStart: () => void;
  repEnd: () => void;
  escape: () => void;
  deleteSelected: () => void;
  removeBoundary: () => void;
  boundary: (dir: number) => void;
  nextIssue: () => void;
  zoom: (dir: number) => void;
  undo: () => void;
  redo: () => void;
  help: () => void;
};

function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
}

export function useShortcuts(handlers: ShortcutHandlers, enabled = true) {
  // Keep the latest handlers in a ref so the listener is attached only once.
  const ref = useRef(handlers);
  ref.current = handlers;

  useEffect(() => {
    if (!enabled) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const h = ref.current;
      if (e.key === "Escape") {
        if (isEditable(e.target)) (e.target as HTMLElement).blur();
        h.escape();
        return;
      }
      if (isEditable(e.target)) return;
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) h.redo();
        else h.undo();
        return;
      }
      if (mod && e.key.toLowerCase() === "y") {
        e.preventDefault();
        h.redo();
        return;
      }
      if (mod || e.altKey) return;
      const arrows = e.key === "ArrowLeft" || e.key === "ArrowRight";
      if (e.repeat && !arrows) return;

      const run = (fn: () => void) => {
        e.preventDefault();
        fn();
      };
      switch (e.key) {
        case " ": return run(h.playPause);
        case "ArrowLeft": return run(() => (e.shiftKey ? h.jump(-5) : h.frame(-1)));
        case "ArrowRight": return run(() => (e.shiftKey ? h.jump(5) : h.frame(1)));
        case "j": case "J": return run(() => h.jump(-10));
        case "l": case "L": return run(() => h.jump(10));
        case "e": case "E": return run(() => h.label("exercising"));
        case "s": case "S": return run(() => h.label("setup"));
        case "r": case "R": return run(() => h.label("rest"));
        case "a": case "A": return run(h.repStart);
        case "d": case "D": return run(h.repEnd);
        case "x": case "X": return run(h.removeBoundary);
        case "Delete": case "Backspace": return run(h.deleteSelected);
        case "[": return run(() => h.boundary(-1));
        case "]": return run(() => h.boundary(1));
        case "n": case "N": return run(h.nextIssue);
        case "-": case "_": return run(() => h.zoom(-1));
        case "=": case "+": return run(() => h.zoom(1));
        case "?": return run(h.help);
        default:
          if (e.key >= "1" && e.key <= "6") return run(() => h.speed(Number(e.key) - 1));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [enabled]);
}

export const SHORTCUTS: Array<{ keys: string[]; action: string; group: string }> = [
  { group: "Playback", keys: ["Space"], action: "Play / pause" },
  { group: "Playback", keys: ["←", "→"], action: "Previous / next frame" },
  { group: "Playback", keys: ["Shift+←", "Shift+→"], action: "Back / forward 5 s" },
  { group: "Playback", keys: ["J", "L"], action: "Back / forward 10 s" },
  { group: "Playback", keys: ["1 … 6"], action: "Speed 0.25× · 0.5× · 1× · 1.5× · 2× · 4×" },
  { group: "Label the timeline", keys: ["E"], action: "Exercising from here on" },
  { group: "Label the timeline", keys: ["S"], action: "Setup from here on" },
  { group: "Label the timeline", keys: ["R"], action: "Rest from here on" },
  { group: "Label the timeline", keys: ["X"], action: "Remove the nearest boundary" },
  { group: "Label the timeline", keys: ["[", "]"], action: "Jump to previous / next boundary" },
  { group: "Reps", keys: ["A"], action: "Rep starts here (pressing again also ends the previous rep)" },
  { group: "Reps", keys: ["D"], action: "Rep ends here" },
  { group: "Reps", keys: ["Esc"], action: "Cancel an open rep" },
  { group: "Reps", keys: ["Delete"], action: "Delete the selected rep" },
  { group: "Other", keys: ["N"], action: "Jump to the next checklist item" },
  { group: "Other", keys: ["−", "="], action: "Zoom timeline out / in" },
  { group: "Other", keys: ["⌘Z", "⇧⌘Z"], action: "Undo / redo" },
  { group: "Other", keys: ["?"], action: "Show all shortcuts" },
];
