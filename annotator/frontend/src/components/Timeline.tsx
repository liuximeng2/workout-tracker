import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ClipInfo, Repetition, Segment } from "../types";
import { formatClock, formatShort } from "../domain/format";
import { LABEL_META, MIN_SEG, setsOf } from "../domain/segments";
import { clampTime, countReps } from "../domain/reps";

export const ZOOM_LEVELS = [10, 20, 30, 60, 120, 300, 600, 1200]; // visible seconds

type Props = {
  duration: number;
  currentTime: number;
  playing: boolean;
  segments: Segment[];
  reps: Repetition[];
  clips: ClipInfo[];
  exerciseName: (segment: Segment) => string;
  selectedRepId: number | null;
  pendingRepStart: number | null;
  zoomIndex: number;
  onZoom: (index: number) => void;
  onSeek: (time: number) => void;
  onSelectRep: (id: number | null) => void;
  onMoveBoundary: (index: number, time: number) => void;
  onUpdateRep: (id: number, start: number, end: number) => void;
};

type Drag =
  | { kind: "boundary"; index: number; time: number; orig: number }
  | { kind: "rep"; id: number; edge: "start" | "end"; start: number; end: number; orig: [number, number] }
  | { kind: "scrub" };

export function Timeline(props: Props) {
  const { duration, currentTime, playing, segments, reps, clips, selectedRepId, pendingRepStart, zoomIndex } = props;
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(800);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [follow, setFollow] = useState(true);

  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const update = () => setWidth(el.clientWidth);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const windowSec = Math.min(ZOOM_LEVELS[zoomIndex], duration || ZOOM_LEVELS[zoomIndex]);
  const pxPerSec = width / Math.max(windowSec, 1);
  const trackWidth = Math.max(width, duration * pxPerSec);
  const x = (t: number) => t * pxPerSec;

  // Keep the playhead in view: page forward while playing, centre it after a jump.
  const lastTime = useRef(currentTime);
  useLayoutEffect(() => {
    const el = viewportRef.current;
    const jumped = Math.abs(currentTime - lastTime.current) > 0.75;
    lastTime.current = currentTime;
    if (!el || !follow || drag) return;
    const px = x(currentTime);
    const left = el.scrollLeft;
    if (px < left || px > left + el.clientWidth * 0.9) {
      el.scrollLeft = playing && !jumped ? px - el.clientWidth * 0.1 : px - el.clientWidth / 2;
    }
  });

  // Keep the playhead at the same screen position when zooming.
  const prevPx = useRef(pxPerSec);
  useLayoutEffect(() => {
    const el = viewportRef.current;
    if (el && prevPx.current !== pxPerSec) {
      el.scrollLeft = currentTime * pxPerSec - el.clientWidth / 2;
      prevPx.current = pxPerSec;
    }
  }, [pxPerSec, currentTime]);

  // Ctrl/⌘ + wheel (or pinch) zooms; plain wheel scrolls like any page.
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (Math.abs(e.deltaY) > Math.abs(e.deltaX) && !e.ctrlKey && !e.metaKey) {
        el.scrollLeft += e.deltaY;
        e.preventDefault();
        setFollow(false);
        return;
      }
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        props.onZoom(Math.min(ZOOM_LEVELS.length - 1, Math.max(0, zoomIndex + (e.deltaY > 0 ? 1 : -1))));
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  });

  const timeAt = (clientX: number) => {
    const el = viewportRef.current;
    if (!el) return 0;
    const rect = el.getBoundingClientRect();
    return clampTime((clientX - rect.left + el.scrollLeft) / pxPerSec, duration);
  };

  // Listeners are attached in the pointerdown handler itself (not in an effect), so even a
  // very fast drag is never missed. A drag that ends where it started changes nothing.
  const dragRef = useRef<Drag | null>(null);
  const beginDrag = (initial: Drag) => {
    dragRef.current = initial;
    setDrag(initial);
    const onMove = (e: PointerEvent) => {
      const d = dragRef.current;
      if (!d) return;
      const t = timeAt(e.clientX);
      let next: Drag = d;
      if (d.kind === "scrub") props.onSeek(t);
      else if (d.kind === "boundary") {
        const left = segments[d.index];
        const right = segments[d.index + 1];
        next = { ...d, time: Math.min(Math.max(t, left.start_time + MIN_SEG), right.end_time - MIN_SEG) };
      } else if (d.edge === "start") next = { ...d, start: Math.min(t, d.end - 0.05) };
      else next = { ...d, end: Math.max(t, d.start + 0.05) };
      dragRef.current = next;
      setDrag(next);
    };
    const onUp = (e: PointerEvent) => {
      onMove(e);
      const d = dragRef.current;
      if (d?.kind === "boundary" && Math.abs(d.time - d.orig) > 1e-3) props.onMoveBoundary(d.index, d.time);
      if (d?.kind === "rep" && (Math.abs(d.start - d.orig[0]) > 1e-3 || Math.abs(d.end - d.orig[1]) > 1e-3)) {
        props.onUpdateRep(d.id, d.start, d.end);
      }
      dragRef.current = null;
      setDrag(null);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  // Only render ticks for the visible part (the track can be 200k px wide when zoomed in).
  const [scrollLeft, setScrollLeft] = useState(0);
  const visibleStart = scrollLeft / pxPerSec;
  const visibleEnd = (scrollLeft + width) / pxPerSec;
  const ticks = useMemo(() => {
    const step = [1, 2, 5, 10, 15, 30, 60, 120, 300].find((s) => s * pxPerSec >= 70) ?? 600;
    const out: number[] = [];
    for (let t = Math.floor(visibleStart / step) * step; t <= Math.min(duration, visibleEnd + step); t += step) out.push(t);
    return out;
  }, [pxPerSec, visibleStart, visibleEnd, duration]);

  const sets = setsOf(segments, reps);
  const setNumberById = new Map(sets.map((s) => [s.segment.segment_id, s]));

  const segTimes = (i: number) => {
    let start = segments[i].start_time;
    let end = segments[i].end_time;
    if (drag?.kind === "boundary") {
      if (drag.index === i) end = drag.time;
      if (drag.index === i - 1) start = drag.time;
    }
    return { start, end };
  };

  return (
    <section className="timeline-panel">
      <div className="timeline-toolbar">
        <div className="zoom-group" role="group" aria-label="Zoom">
          <button type="button" title="Zoom out (−)" disabled={zoomIndex >= ZOOM_LEVELS.length - 1} onClick={() => props.onZoom(zoomIndex + 1)}>−</button>
          <span className="zoom-label">{windowSec >= 60 ? `${Math.round(windowSec / 60)} min` : `${windowSec} s`} view</span>
          <button type="button" title="Zoom in (=)" disabled={zoomIndex <= 0} onClick={() => props.onZoom(zoomIndex - 1)}>+</button>
        </div>
        <label className="follow-toggle" title="Keep the playhead in view">
          <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow playhead
        </label>
        <span className="muted hint">Click to seek · drag a boundary or rep edge to adjust · ⌘/Ctrl + scroll to zoom</span>
      </div>

      <Overview {...props} visibleStart={visibleStart} visibleEnd={visibleEnd} />

      <div
        className="timeline-viewport"
        ref={viewportRef}
        onScroll={(e) => setScrollLeft(e.currentTarget.scrollLeft)}
      >
        <div
          className="timeline-track"
          style={{ width: trackWidth }}
          onPointerDown={(e) => {
            if ((e.target as HTMLElement).closest(".handle, .rep-block")) return;
            props.onSelectRep(null);
            props.onSeek(timeAt(e.clientX));
            setFollow(true);
            beginDrag({ kind: "scrub" });
          }}
        >
          <div className="ruler">
            {ticks.map((t) => (
              <span key={t} className="tick" style={{ left: x(t) }}>{formatShort(t)}</span>
            ))}
          </div>

          <div className="lane lane-segments">
            <span className="lane-title">Activity</span>
            {segments.map((seg, i) => {
              const { start, end } = segTimes(i);
              const w = x(end) - x(start);
              if (x(end) < scrollLeft - 50 || x(start) > scrollLeft + width + 50) return null;
              const set = setNumberById.get(seg.segment_id);
              const text = set
                ? `Set ${set.setNumber} · ${props.exerciseName(seg)} · ${seg.set?.reps_unknown ? "?" : countReps(set.reps)} reps`
                : LABEL_META[seg.label].name;
              return (
                <div
                  key={seg.segment_id}
                  className={`seg-block seg-${seg.label}`}
                  style={{ left: x(start), width: Math.max(1, w) }}
                  title={`${text}\n${formatClock(start)} → ${formatClock(end)}`}
                >
                  {w > 50 && (
                    <span className="seg-text" style={{ marginLeft: x(start) < scrollLeft + 60 ? Math.max(0, Math.min(scrollLeft + 60 - x(start), w - 160)) : 0 }}>
                      {text}
                    </span>
                  )}
                </div>
              );
            })}
            {segments.slice(0, -1).map((seg, i) => {
              const t = drag?.kind === "boundary" && drag.index === i ? drag.time : seg.end_time;
              return (
                <span
                  key={`b-${seg.segment_id}`}
                  className={`handle boundary-handle ${drag?.kind === "boundary" && drag.index === i ? "dragging" : ""}`}
                  style={{ left: x(t) }}
                  title={`Boundary at ${formatClock(t)}: drag to move`}
                  onPointerDown={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    beginDrag({ kind: "boundary", index: i, time: seg.end_time, orig: seg.end_time });
                  }}
                />
              );
            })}
          </div>

          <div className="lane lane-reps">
            <span className="lane-title">Reps</span>
            {reps.map((rep) => {
              const live = drag?.kind === "rep" && drag.id === rep.repetition_id ? drag : null;
              const start = live ? live.start : rep.start_time;
              const end = live ? live.end : rep.end_time;
              const w = Math.max(3, x(end) - x(start));
              const selected = rep.repetition_id === selectedRepId;
              return (
                <div
                  key={rep.repetition_id}
                  className={`rep-block q-${rep.quality} ${selected ? "selected" : ""}`}
                  style={{ left: x(start), width: w }}
                  title={`Rep ${rep.repetition_id}: ${formatClock(start)} → ${formatClock(end)}`}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    props.onSelectRep(rep.repetition_id);
                    props.onSeek(rep.start_time);
                  }}
                >
                  {w > 22 && <span className="rep-text">{rep.repetition_id}</span>}
                  {(["start", "end"] as const).map((edge) => (
                    <span
                      key={edge}
                      className={`handle rep-handle ${edge}`}
                      onPointerDown={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        props.onSelectRep(rep.repetition_id);
                        beginDrag({ kind: "rep", id: rep.repetition_id, edge, start: rep.start_time, end: rep.end_time, orig: [rep.start_time, rep.end_time] });
                      }}
                    />
                  ))}
                </div>
              );
            })}
            {pendingRepStart != null && (
              <div
                className="rep-block pending"
                style={{ left: x(Math.min(pendingRepStart, currentTime)), width: Math.max(3, Math.abs(x(currentTime) - x(pendingRepStart))) }}
              >
                <span className="rep-text">new</span>
              </div>
            )}
          </div>

          {clips.slice(1).map((c) => (
            <span key={c.file} className="clip-line" style={{ left: x(c.session_offset_s) }} title={`Clip boundary: ${c.file} starts here`} />
          ))}
          <div className="playhead" style={{ left: x(currentTime) }} />
        </div>
      </div>
    </section>
  );
}

/** Whole-session strip: where you are, what's labeled, click to jump. */
function Overview({
  duration, currentTime, segments, clips, onSeek, visibleStart, visibleEnd,
}: Props & { visibleStart: number; visibleEnd: number }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [down, setDown] = useState(false);
  const pct = (t: number) => `${(t / Math.max(duration, 1)) * 100}%`;
  const seekAt = (clientX: number) => {
    const rect = ref.current?.getBoundingClientRect();
    if (rect) onSeek(clampTime(((clientX - rect.left) / rect.width) * duration, duration));
  };
  return (
    <div
      className="overview"
      ref={ref}
      title="Whole session: click or drag to jump"
      onPointerDown={(e) => {
        setDown(true);
        (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
        seekAt(e.clientX);
      }}
      onPointerMove={(e) => down && seekAt(e.clientX)}
      onPointerUp={() => setDown(false)}
    >
      {segments.map((s) => (
        <span key={s.segment_id} className={`ov-seg seg-${s.label}`} style={{ left: pct(s.start_time), width: pct(s.end_time - s.start_time) }} />
      ))}
      {clips.slice(1).map((c) => (
        <span key={c.file} className="ov-clip" style={{ left: pct(c.session_offset_s) }} />
      ))}
      <span className="ov-window" style={{ left: pct(visibleStart), width: pct(Math.max(0, visibleEnd - visibleStart)) }} />
      <span className="ov-playhead" style={{ left: pct(currentTime) }} />
    </div>
  );
}
