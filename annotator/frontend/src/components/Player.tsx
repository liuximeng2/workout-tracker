import type { Player as PlayerApi } from "../hooks/usePlayer";
import { SPEEDS } from "../hooks/usePlayer";
import type { ClipInfo, Segment } from "../types";
import { formatClock } from "../domain/format";
import { LABEL_META } from "../domain/segments";

type Props = {
  src: string;
  player: PlayerApi;
  duration: number;
  clips: ClipInfo[];
  segment: Segment | null;
  setNumber: number | null;
  setReps: number | null; // null = reps unknown
  pendingRepStart: number | null;
  mediaError: string | null;
  onMediaError: () => void;
  onReady: () => void;
};

export function Player({ src, player, duration, clips, segment, setNumber, setReps, pendingRepStart, mediaError, onMediaError, onReady }: Props) {
  const t = player.currentTime;
  const clip = [...clips].reverse().find((c) => c.session_offset_s <= t + 1e-6) ?? clips[0];

  return (
    <section className="player-panel">
      <div className="player-stage">
        <video
          ref={player.videoRef}
          key={src}
          src={src}
          muted
          playsInline
          preload="auto"
          onLoadedMetadata={() => {
            player.onLoadedMetadata();
            onReady();
          }}
          onTimeUpdate={player.onTimeUpdate}
          onSeeked={player.onSeeked}
          onPlay={player.onPlay}
          onPause={player.onPause}
          onClick={player.playPause}
          onError={onMediaError}
        />
        {mediaError && <div className="stage-message">{mediaError}</div>}
        {segment && (
          <div className="stage-overlay top-left">
            <span className={`label-pill seg-${segment.label}`}>{LABEL_META[segment.label].name}</span>
            {setNumber != null && (
              <span className="overlay-chip">
                Set {setNumber} · {setReps == null ? "? reps" : `${setReps} rep${setReps === 1 ? "" : "s"}`}
              </span>
            )}
          </div>
        )}
        {pendingRepStart != null && (
          <div className="stage-overlay bottom">
            <span className="pending-badge">
              ● Rep open since {formatClock(pendingRepStart)}: <kbd>D</kbd> to end · <kbd>A</kbd> to end and start the next · <kbd>Esc</kbd> to cancel
            </span>
          </div>
        )}
        {player.paused && !mediaError && (
          <button type="button" className="big-play" onClick={player.playPause} aria-label="Play">▶</button>
        )}
      </div>

      <div className="player-controls">
        <button type="button" className="icon-btn" title="Back 5 s (Shift+←)" onClick={() => player.jump(-5)}>«</button>
        <button type="button" className="icon-btn" title="Previous frame (←)" onClick={() => player.stepFrame(-1)}>‹</button>
        <button type="button" className="play-btn" onClick={player.playPause} title="Play / pause (Space)">
          {player.paused ? "▶ Play" : "❚❚ Pause"}
        </button>
        <button type="button" className="icon-btn" title="Next frame (→)" onClick={() => player.stepFrame(1)}>›</button>
        <button type="button" className="icon-btn" title="Forward 5 s (Shift+→)" onClick={() => player.jump(5)}>»</button>
        <div className="time-readout">
          <strong>{formatClock(t)}</strong>
          <span className="muted"> / {formatClock(duration, 0)}</span>
          {clip && (
            <div className="clip-readout" title="Which original clip this moment comes from">
              {clip.file.replace(/_singular_display\.MOV$/i, "")} @ {formatClock(t - clip.session_offset_s, 1)}
            </div>
          )}
        </div>
        <div className="speed-group" role="group" aria-label="Playback speed">
          {SPEEDS.map((value, i) => (
            <button
              key={value}
              type="button"
              className={value === player.speed ? "active" : ""}
              title={`Speed ${value}× (${i + 1})`}
              onClick={() => player.setSpeed(value)}
            >
              {value}×
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
