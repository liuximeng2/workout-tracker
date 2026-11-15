import { useCallback, useEffect, useRef, useState } from "react";
import { clampTime, frameDuration, snapToFrame } from "../domain/reps";

export const SPEEDS = [0.25, 0.5, 1, 1.5, 2, 4];

export function usePlayer(fps: number, duration: number) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [paused, setPaused] = useState(true);
  const [speed, setSpeedState] = useState(1);
  const rafRef = useRef(0);

  const sync = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    setCurrentTime(video.currentTime);
    setPaused(video.paused);
  }, []);

  // Smooth playhead while playing (timeupdate alone only fires ~4×/s).
  useEffect(() => {
    const tick = () => {
      const video = videoRef.current;
      if (video && !video.paused && !video.ended) {
        setCurrentTime(video.currentTime);
        rafRef.current = requestAnimationFrame(tick);
      }
    };
    if (!paused) rafRef.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafRef.current);
  }, [paused]);

  const seek = useCallback(
    (time: number) => {
      const video = videoRef.current;
      if (!video) return;
      const next = clampTime(time, duration || video.duration || 0);
      video.currentTime = next;
      setCurrentTime(next);
    },
    [duration],
  );

  const playPause = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) void video.play();
    else video.pause();
  }, []);

  const pause = useCallback(() => videoRef.current?.pause(), []);

  const stepFrame = useCallback(
    (direction: number) => {
      const video = videoRef.current;
      if (!video) return;
      video.pause();
      seek(snapToFrame(video.currentTime + direction * frameDuration(fps), fps));
    },
    [fps, seek],
  );

  const jump = useCallback((delta: number) => {
    const video = videoRef.current;
    if (video) seek(video.currentTime + delta);
  }, [seek]);

  const setSpeed = useCallback((value: number) => {
    setSpeedState(value);
    if (videoRef.current) videoRef.current.playbackRate = value;
  }, []);

  const now = useCallback(() => videoRef.current?.currentTime ?? 0, []);

  return {
    videoRef,
    currentTime,
    paused,
    speed,
    seek,
    playPause,
    pause,
    stepFrame,
    jump,
    setSpeed,
    now,
    onLoadedMetadata: () => {
      if (videoRef.current) videoRef.current.playbackRate = speed;
      sync();
    },
    onTimeUpdate: sync,
    onSeeked: sync,
    onPlay: () => setPaused(false),
    onPause: () => {
      setPaused(true);
      sync();
    },
  };
}

export type Player = ReturnType<typeof usePlayer>;
