import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { api, download, exportUrls } from "./api/client";
import { ActionBar } from "./components/ActionBar";
import { Checklist, SetsList } from "./components/Checklist";
import { NameDialog, ShortcutsModal, Toasts, type Toast } from "./components/Overlays";
import { Player } from "./components/Player";
import { SessionSidebar } from "./components/SessionSidebar";
import { SetPanel } from "./components/SetPanel";
import { Timeline, ZOOM_LEVELS } from "./components/Timeline";
import { formatShort } from "./domain/format";
import { boundaries, labelFrom, LABEL_META, moveBoundary, nearestBoundary, removeBoundary, segmentIndexAt, setsOf } from "./domain/segments";
import { validateAnnotation } from "./domain/validation";
import { countReps } from "./domain/reps";
import { usePlayer, SPEEDS } from "./hooks/usePlayer";
import { useShortcuts } from "./hooks/useShortcuts";
import { createHistory, reduceHistory, type HistoryAction } from "./state/session";
import type { DatasetResponse, ExerciseType, Repetition, SegmentLabel, SessionAnnotation } from "./types";

type SaveState = "saved" | "saving" | "unsaved" | "error";

// Per-browser conveniences only; every annotation is saved on the server.
const store = {
  get(key: string): string | null {
    try { return localStorage.getItem(`wt.${key}`); } catch { return null; }
  },
  set(key: string, value: string) {
    try { localStorage.setItem(`wt.${key}`, value); } catch { /* storage blocked: fine */ }
  },
};

const PLACEHOLDER: SessionAnnotation = {
  schema_version: 1, tool_version: "", session_id: "", annotator_id: "", duration_seconds: 0, fps: 30,
  annotation_status: "unannotated", notes: "", segments: [], repetitions: [], created_at: null, updated_at: null,
};

export function App() {
  const [annotator, setAnnotator] = useState<string | null>(() => store.get("annotator"));
  const [askName, setAskName] = useState(false);
  const [dataset, setDataset] = useState<DatasetResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [history, dispatchHistory] = useReducer(reduceHistory, null, () => createHistory(PLACEHOLDER));
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [showHelp, setShowHelp] = useState(() => !store.get("seenHelp"));
  const [zoomIndex, setZoomIndex] = useState(() => {
    const raw = store.get("zoom");
    const v = raw == null ? NaN : Number(raw);
    return Number.isInteger(v) && v >= 0 && v < ZOOM_LEVELS.length ? v : 3; // default: 60 s view
  });
  const [mediaError, setMediaError] = useState<string | null>(null);

  const { annotation, pendingRepStart, selectedRepId } = history.present;
  const annotationRef = useRef(annotation);
  annotationRef.current = annotation;
  const dirtyRef = useRef(false);
  const loaded = annotation.session_id !== "";
  const duration = annotation.duration_seconds;
  const player = usePlayer(annotation.fps, duration);

  // ---------------------------------------------------------------- toasts
  const toastId = useRef(0);
  const toast = useCallback((text: string, kind: Toast["kind"] = "info", action?: Toast["action"]) => {
    const id = ++toastId.current;
    setToasts((list) => [...list.slice(-3), { id, text, kind, action }]);
    window.setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), action ? 6000 : 3500);
  }, []);
  const dismiss = (id: number) => setToasts((list) => list.filter((t) => t.id !== id));

  // ---------------------------------------------------------------- saving
  const dispatch = useCallback((action: HistoryAction) => {
    if (action.type !== "hydrate" && action.type !== "selectRep") {
      dirtyRef.current = true;
      setSaveState("unsaved");
    }
    dispatchHistory(action);
  }, []);
  const undo = useCallback(() => dispatch({ type: "undo" }), [dispatch]);
  const undoAction = { label: "Undo", run: undo };

  const refreshDataset = useCallback(async () => {
    const data = await api.dataset(annotator);
    setDataset(data);
    return data;
  }, [annotator]);

  const flushSave = useCallback(async () => {
    if (!dirtyRef.current) return;
    const payload = annotationRef.current;
    if (!payload.session_id) return;
    dirtyRef.current = false;
    setSaveState("saving");
    try {
      await api.save(payload);
      setSaveState(dirtyRef.current ? "unsaved" : "saved");
      void refreshDataset();
    } catch (error) {
      dirtyRef.current = true;
      setSaveState("error");
      toast(`Couldn't save: ${error instanceof Error ? error.message : "unknown error"}. Retrying…`, "error");
    }
  }, [refreshDataset, toast]);

  useEffect(() => {
    if (!dirtyRef.current) return;
    const timer = window.setTimeout(() => void flushSave(), saveState === "error" ? 3000 : 500);
    return () => window.clearTimeout(timer);
  }, [annotation, flushSave, saveState]);

  useEffect(() => {
    const onLeave = (e: BeforeUnloadEvent) => {
      if (dirtyRef.current) {
        void flushSave();
        e.preventDefault();
      }
    };
    window.addEventListener("beforeunload", onLeave);
    return () => window.removeEventListener("beforeunload", onLeave);
  }, [flushSave]);

  // ---------------------------------------------------------------- loading
  const positionKey = (sid: string) => `pos.${annotator}.${sid}`;
  const savePosition = useCallback(() => {
    if (annotationRef.current.session_id) store.set(positionKey(annotationRef.current.session_id), String(player.now()));
  }, [player]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadSession = useCallback(
    async (sessionId: string) => {
      if (!annotator) return;
      savePosition();
      player.pause();
      await flushSave();
      try {
        const loadedAnnotation = await api.annotation(sessionId, annotator);
        dirtyRef.current = false;
        dispatchHistory({ type: "hydrate", annotation: loadedAnnotation });
        setCurrentId(sessionId);
        setMediaError(null);
        setSaveState("saved");
        store.set("session", sessionId);
      } catch (error) {
        toast(error instanceof Error ? error.message : "Could not load session", "error");
      }
    },
    [annotator, flushSave, player, savePosition, toast],
  );

  useEffect(() => {
    if (!annotator) return;
    setDataset(null);
    refreshDataset()
      .then((data) => {
        const remembered = store.get("session");
        const first = data.sessions.find((s) => s.session_id === remembered) ?? data.sessions[0];
        if (first) return loadSession(first.session_id);
      })
      .catch((error: Error) => setLoadError(error.message));
    // Reload only when the annotator changes.
  }, [annotator]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (player.paused) savePosition();
  }, [player.paused, savePosition]);

  // ---------------------------------------------------------------- derived
  const validation = useMemo(() => validateAnnotation(annotation, pendingRepStart), [annotation, pendingRepStart]);
  const sets = useMemo(() => setsOf(annotation.segments, annotation.repetitions), [annotation.segments, annotation.repetitions]);
  const segIndex = loaded ? segmentIndexAt(annotation.segments, player.currentTime) : -1;
  const segment = segIndex >= 0 ? annotation.segments[segIndex] : null;
  const currentSet = segment ? sets.find((s) => s.segment.segment_id === segment.segment_id) ?? null : null;
  const session = dataset?.sessions.find((s) => s.session_id === currentId) ?? null;
  const exerciseTypes = dataset?.exercise_types ?? [];
  const exerciseName = useCallback(
    (seg: { set: { exercise_unknown: boolean; exercise_type_id: number | null } | null }) =>
      seg.set?.exercise_unknown ? "unknown" : exerciseTypes.find((t) => t.id === seg.set?.exercise_type_id)?.display_name ?? "exercise?",
    [exerciseTypes],
  );

  // ---------------------------------------------------------------- actions
  const orphanCount = (a: SessionAnnotation) =>
    a.repetitions.filter((r) => {
      const owner = a.segments.find((s) => r.midpoint >= s.start_time && r.midpoint < s.end_time);
      return !owner || owner.label !== "exercising";
    }).length;

  const applySegments = (segments: SessionAnnotation["segments"], message?: string) => {
    const before = orphanCount(annotation);
    const after = orphanCount({ ...annotation, segments });
    dispatch({ type: "setSegments", segments });
    if (after > before) toast(`${after - before} rep(s) are now outside a set.`, "error", undoAction);
    else if (message) toast(message, "info", undoAction);
  };

  const label = (l: SegmentLabel) => {
    if (!loaded) return;
    const t = player.now();
    const result = labelFrom(annotation.segments, t, l, duration);
    if (!result) {
      toast(`Already ${LABEL_META[l].name.toLowerCase()} here.`);
      return;
    }
    applySegments(
      result.segments,
      result.copiedFromSet != null
        ? `New set at ${formatShort(t)}. Exercise and weight copied from Set ${result.copiedFromSet}; check them.`
        : undefined,
    );
  };

  const repStart = () => {
    const t = player.now();
    const seg = annotation.segments[segmentIndexAt(annotation.segments, t)];
    if (pendingRepStart == null && seg?.label !== "exercising") {
      toast("Reps go inside a set. Press E where the set starts first.", "error");
      return;
    }
    dispatch({ type: "markRepStart", time: t });
  };
  const repEnd = () => {
    if (pendingRepStart == null) {
      toast("No rep is open. Press A where the rep starts first.", "error");
      return;
    }
    if (player.now() <= pendingRepStart) {
      toast("The rep end must be after its start.", "error");
      return;
    }
    dispatch({ type: "markRepEnd", time: player.now() });
  };

  const removeNearestBoundary = () => {
    const i = nearestBoundary(annotation.segments, player.now(), ZOOM_LEVELS[zoomIndex] / 2);
    if (i == null) {
      toast("No boundary nearby. Move the playhead close to one.", "error");
      return;
    }
    applySegments(removeBoundary(annotation.segments, i, duration), `Boundary at ${formatShort(annotation.segments[i].end_time)} removed.`);
  };

  const jumpBoundary = (dir: number) => {
    const t = player.now();
    const all = [0, ...boundaries(annotation.segments), duration];
    const target = dir < 0 ? [...all].reverse().find((b) => b < t - 0.05) : all.find((b) => b > t + 0.05);
    if (target != null) player.seek(target + (dir > 0 ? 0.001 : 0.001));
  };

  const nextIssue = () => {
    const timed = validation.issues.filter((i) => i.time != null).map((i) => i.time as number).sort((a, b) => a - b);
    if (!timed.length) {
      toast(validation.ok ? "Nothing left to fix 🎉" : "The remaining items aren't tied to a time.");
      return;
    }
    const t = player.now();
    player.seek((timed.find((x) => x > t + 0.05) ?? timed[0]) + 0.001);
  };

  const deleteSelectedRep = () => {
    if (selectedRepId == null) {
      toast("Select a rep first (click it on the timeline).");
      return;
    }
    dispatch({ type: "deleteRep", id: selectedRepId });
    toast(`Rep ${selectedRepId} deleted.`, "info", undoAction);
  };

  const moveSegmentEdge = (index: number, time: number) => {
    if (index < 0 || index >= annotation.segments.length - 1) return;
    applySegments(moveBoundary(annotation.segments, index, time));
  };

  const onCreateType = useCallback(async (displayName: string): Promise<ExerciseType> => {
    const created = await api.addExerciseType(displayName);
    setDataset((d) => (d ? { ...d, exercise_types: [...d.exercise_types.filter((t) => t.id !== created.id), created] } : d));
    toast(`Added “${created.display_name}” to the exercise list.`);
    return created;
  }, [toast]);

  const complete = async () => {
    try {
      const saved = await api.complete(annotation);
      dirtyRef.current = false;
      dispatchHistory({ type: "hydrate", annotation: saved });
      setSaveState("saved");
      await refreshDataset();
      toast("Session marked complete 🎉 Thank you!");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not mark complete", "error");
    }
  };
  const reopen = async () => {
    await flushSave();
    const saved = await api.reopen(annotation.session_id, annotation.annotator_id);
    dispatchHistory({ type: "hydrate", annotation: saved });
    void refreshDataset();
  };

  const setZoom = (i: number) => {
    const next = Math.min(ZOOM_LEVELS.length - 1, Math.max(0, i));
    setZoomIndex(next);
    store.set("zoom", String(next));
  };

  const closeHelp = () => {
    setShowHelp(false);
    store.set("seenHelp", "1");
  };

  useShortcuts(
    {
      playPause: player.playPause,
      frame: player.stepFrame,
      jump: player.jump,
      speed: (i) => player.setSpeed(SPEEDS[i]),
      label,
      repStart,
      repEnd,
      escape: () => {
        if (showHelp) closeHelp();
        else if (pendingRepStart != null) dispatch({ type: "cancelPending" });
        else if (selectedRepId != null) dispatch({ type: "selectRep", id: null });
      },
      deleteSelected: deleteSelectedRep,
      removeBoundary: removeNearestBoundary,
      boundary: jumpBoundary,
      nextIssue,
      zoom: (dir) => setZoom(zoomIndex - dir),
      undo,
      redo: () => dispatch({ type: "redo" }),
      help: () => setShowHelp((v) => !v),
    },
    loaded && !askName && !showHelp,
  );

  // ---------------------------------------------------------------- render
  if (!annotator || askName) {
    return (
      <NameDialog
        initial={annotator ?? ""}
        known={dataset?.annotators ?? []}
        onCancel={annotator ? () => setAskName(false) : undefined}
        onSubmit={async (name) => {
          await flushSave();
          store.set("annotator", name);
          setAskName(false);
          setAnnotator(name);
        }}
      />
    );
  }
  if (loadError) {
    return (
      <div className="boot-message">
        <h1>Can't load the sessions</h1>
        <p>{loadError}</p>
        <p className="muted">Is the API running? Start everything with <code>annotator/dev.sh</code>.</p>
      </div>
    );
  }
  if (!dataset) return <div className="boot-message">Loading…</div>;

  return (
    <div className="app">
      <header className="app-header">
        <div className="brand">
          <span className="logo" aria-hidden>🏋️</span>
          <div>
            <h1>{dataset.dataset_name}</h1>
            <p>Session annotator</p>
          </div>
        </div>
        <div className="header-center">
          {session && <strong>{session.session_id.replace("_", " ")}</strong>}
          <span className={`save-dot ${saveState}`}>
            {{ saved: "All changes saved", saving: "Saving…", unsaved: "Unsaved changes", error: "Save failed, retrying" }[saveState]}
          </span>
        </div>
        <div className="header-actions">
          <button type="button" onClick={undo} disabled={!history.past.length} title="Undo (⌘Z)">↶ Undo</button>
          <button type="button" onClick={() => dispatch({ type: "redo" })} disabled={!history.future.length} title="Redo (⇧⌘Z)">↷ Redo</button>
          <span className="divider" />
          <button type="button" disabled={!loaded} onClick={() => void flushSave().then(() => download(exportUrls.workoutLog(annotation.session_id, annotator)))} title="The PROJECT.md §5.2 workout log for this session">
            Export log
          </button>
          <button type="button" onClick={() => void flushSave().then(() => download(exportUrls.setsCsv(annotator)))} title="All your sets, all sessions">
            Export CSV
          </button>
          <span className="divider" />
          <button type="button" onClick={() => setShowHelp(true)}>Shortcuts <kbd>?</kbd></button>
        </div>
      </header>

      <div className="workspace">
        <SessionSidebar
          sessions={dataset.sessions}
          currentId={currentId}
          annotator={annotator}
          onSelect={(id) => void loadSession(id)}
          onChangeAnnotator={() => setAskName(true)}
        />

        <main className="center-pane">
          {session && loaded ? (
            <>
              <Player
                src={session.media_url}
                player={player}
                duration={duration}
                clips={session.clips}
                segment={segment}
                setNumber={currentSet?.setNumber ?? null}
                setReps={currentSet ? countReps(currentSet.reps) : 0}
                pendingRepStart={pendingRepStart}
                mediaError={!session.media_available ? "Video not found. Run: python3 data/scripts/make_proxies.py" : mediaError}
                onMediaError={() => setMediaError("The video failed to load. Check that data/proxies/ exists and reload.")}
                onReady={() => {
                  // Resume where this annotator left off in this session.
                  const saved = Number(store.get(positionKey(annotation.session_id)));
                  if (saved > 0 && saved < duration) player.seek(saved);
                }}
              />
              <ActionBar
                currentLabel={segment?.label ?? null}
                inSet={segment?.label === "exercising"}
                repOpen={pendingRepStart != null}
                onLabel={label}
                onRepStart={repStart}
                onRepEnd={repEnd}
                onRemoveBoundary={removeNearestBoundary}
              />
              <Timeline
                duration={duration}
                currentTime={player.currentTime}
                playing={!player.paused}
                segments={annotation.segments}
                reps={annotation.repetitions}
                clips={session.clips}
                exerciseName={exerciseName}
                selectedRepId={selectedRepId}
                pendingRepStart={pendingRepStart}
                zoomIndex={zoomIndex}
                onZoom={setZoom}
                onSeek={player.seek}
                onSelectRep={(id) => dispatch({ type: "selectRep", id })}
                onMoveBoundary={moveSegmentEdge}
                onUpdateRep={(id, start, end) => dispatch({ type: "updateRep", id, patch: { start_time: start, end_time: end } })}
              />
            </>
          ) : (
            <div className="boot-message">Pick a session on the left.</div>
          )}
        </main>

        <aside className="sidebar right-sidebar">
          {segment && (
            <SetPanel
              key={segment.segment_id}
              segment={segment}
              segmentIndex={segIndex}
              segmentCount={annotation.segments.length}
              setNumber={currentSet?.setNumber ?? null}
              reps={currentSet?.reps ?? []}
              exerciseTypes={exerciseTypes}
              selectedRepId={selectedRepId}
              onPatchSet={(patch) => dispatch({ type: "patchSet", id: segment.segment_id, patch })}
              onNotes={(notes) => dispatch({ type: "patchSegment", id: segment.segment_id, patch: { notes } })}
              onMoveStart={(t) => moveSegmentEdge(segIndex - 1, t)}
              onMoveEnd={(t) => moveSegmentEdge(segIndex, t)}
              onLabel={label}
              onSeek={player.seek}
              onSelectRep={(id) => dispatch({ type: "selectRep", id })}
              onUpdateRep={(id, patch: Partial<Repetition>) => dispatch({ type: "updateRep", id, patch })}
              onDeleteRep={(id) => {
                dispatch({ type: "deleteRep", id });
                toast(`Rep deleted.`, "info", undoAction);
              }}
              onCreateType={onCreateType}
            />
          )}
          <Checklist
            validation={validation}
            status={annotation.annotation_status}
            onJump={(t) => player.seek(t + 0.001)}
            onComplete={() => void complete()}
            onReopen={() => void reopen()}
          />
          <SetsList sets={sets} exerciseTypes={exerciseTypes} currentSegmentId={segment?.segment_id ?? null} onJump={player.seek} />
        </aside>
      </div>

      {showHelp && <ShortcutsModal onClose={closeHelp} />}
      <Toasts toasts={toasts} onDismiss={dismiss} />
    </div>
  );
}
