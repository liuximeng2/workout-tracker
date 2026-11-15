/** 83.456 -> "1:23.46" */
export function formatClock(seconds: number, digits = 2): string {
  if (!Number.isFinite(seconds)) return "0:00";
  const sign = seconds < 0 ? "-" : "";
  const abs = Math.abs(seconds);
  const m = Math.floor(abs / 60);
  const s = abs - m * 60;
  const width = digits > 0 ? digits + 3 : 2;
  return `${sign}${m}:${s.toFixed(digits).padStart(width, "0")}`;
}

/** 83.456 -> "1:23" */
export const formatShort = (seconds: number) => formatClock(Math.floor(seconds), 0);

/** 12.3 -> "12.3 s", 95 -> "1 min 35 s" */
export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds - m * 60);
  return s ? `${m} min ${s} s` : `${m} min`;
}

/** Accepts "83.4", "1:23.4" or "1:23". */
export function parseTimestamp(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (trimmed.includes(":")) {
    const [m, s] = trimmed.split(":");
    const minutes = Number(m);
    const secs = Number(s);
    if (!Number.isFinite(minutes) || !Number.isFinite(secs)) return null;
    return minutes * 60 + secs;
  }
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

export function formatDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}
