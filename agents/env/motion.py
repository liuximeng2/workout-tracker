"""Camera motion marks for contact sheets: which way the camera (the wearer's head) moved during each tile.

Lifts where the weight is out of view (squats, dips, overhead work) show up as a regular up/down rhythm of
the head. The motion is measured, not guessed: the proxy is decoded at FPS frames per second at low
resolution, consecutive frames are aligned by phase correlation (a global image shift), the shifts are
summed into a camera path, and slow drift is removed. Each tile covers [t - step/2, t + step/2] and gets one
mark:

    up / down / sideways   net movement over the interval (an arrow)
    back_and_forth         moved a lot but ended near where it started (a double arrow), e.g. a fast rep
    still                  hardly moved (a small ring)

Image coordinates: +y = the view moved down, +x = right.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw

from . import frames as F

FPS = 10              # motion samples per second
WIDTH = 180           # analysis width in px (shifts are measured at this resolution)
SCALE = 25.0          # px at WIDTH; marks use tanh(movement / SCALE): rep-sized motion is clear, jolts saturate
DETREND_S = 8.0       # slow drift removed with a moving average this long
STILL, BACK = 0.12, 0.35   # squashed-magnitude thresholds (0-1) for "still" and "moved and came back"

UP, DOWN, SIDEWAYS, BACK_COLOR = (42, 120, 214), (235, 104, 52), (98, 80, 214), (27, 175, 122)
LEGEND = ("Motion marks show how the camera (the wearer's head) moved during each tile's time: blue arrow = "
          "moved up, orange arrow = moved down, violet arrow = moved sideways, green double arrow = moved and "
          "came back within the tile, small ring = still. Arrow length = amount of movement.")


@dataclass
class Mark:
    kind: str             # up | down | sideways | back_and_forth | still
    dx: float             # squashed net (or back-and-forth axis) movement, -1..1
    dy: float


def shifts(frames: np.ndarray) -> np.ndarray:
    """(dy, dx) of each frame relative to the previous one, by phase correlation; row 0 is (0, 0)."""
    n, h, w = frames.shape
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    spec = np.fft.rfft2((frames - frames.mean(axis=(1, 2), keepdims=True)) * win)
    out = np.zeros((n, 2), np.float32)
    for i in range(1, n):
        cross = spec[i - 1] * np.conj(spec[i])
        corr = np.fft.irfft2(cross / (np.abs(cross) + 1e-6), s=(h, w))
        y, x = np.unravel_index(np.argmax(corr), corr.shape)
        out[i] = (y if y < h // 2 else y - h, x if x < w // 2 else x - w)
    return out


def _detrend(p: np.ndarray) -> np.ndarray:
    k = int(DETREND_S * FPS) | 1
    if len(p) < 2:
        return p - p.mean() if len(p) else p
    pad = np.pad(p, (k // 2, k // 2), mode="edge")
    return p - np.convolve(pad, np.ones(k) / k, mode="valid")


def _decode_gray(session_id: str, a: float, b: float) -> np.ndarray:
    l, t, r, btm = F.content_box(session_id, a)
    h = max(2, round(WIDTH * (btm - t) / (r - l) / 2) * 2)
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}",
           "-i", str(F.session_video(session_id).proxy),
           "-vf", f"crop={r - l}:{btm - t}:{l}:{t},fps={FPS},scale={WIDTH}:{h},format=gray", "-f", "rawvideo", "-"]
    with F.FFMPEG_SLOTS:
        raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, WIDTH).astype(np.float32)


def camera_path(session_id: str, t0: float, t1: float) -> tuple[float, np.ndarray]:
    """(time of sample 0, array of (x, y) camera positions at FPS) covering [t0, t1], drift removed."""
    end = F.viewable_until(session_id)
    a = max(0.0, t0 - DETREND_S / 2)
    b = min(end, t1 + DETREND_S / 2)
    frames = _decode_gray(session_id, a, b)
    if len(frames) == 0:
        return a, np.zeros((1, 2), np.float32)
    d = shifts(frames)
    pos = np.stack([_detrend(np.cumsum(d[:, 1])), _detrend(np.cumsum(d[:, 0]))], axis=1)
    return a, pos


def _squash(v: np.ndarray) -> np.ndarray:
    m = float(np.hypot(*v))
    return v * 0.0 if m < 1e-6 else v * (np.tanh(m / SCALE) / m)


def classify(path: np.ndarray) -> Mark:
    """One tile's mark from its stretch of the camera path ((x, y) rows)."""
    if len(path) < 2:
        return Mark("still", 0.0, 0.0)
    rel = path - path[0]
    net = _squash(rel[-1])
    peak = max(float(np.tanh(np.hypot(*r) / SCALE)) for r in rel)
    if np.hypot(*net) < STILL:
        if peak >= BACK:
            span_x, span_y = np.ptp(rel[:, 0]), np.ptp(rel[:, 1])
            axis = np.array([0.0, 1.0]) if span_y >= span_x else np.array([1.0, 0.0])
            return Mark("back_and_forth", *(axis * peak))
        return Mark("still", 0.0, 0.0)
    dx, dy = float(net[0]), float(net[1])
    kind = "sideways" if abs(dx) > abs(dy) else ("down" if dy > 0 else "up")
    return Mark(kind, dx, dy)


def marks(session_id: str, times: list[float]) -> list[Mark]:
    """One mark per tile time; each tile covers half the spacing to its neighbours on either side."""
    if len(times) < 2:
        return [Mark("still", 0.0, 0.0) for _ in times]
    step = times[1] - times[0]
    t_first, pos = camera_path(session_id, times[0] - step / 2, times[-1] + step / 2)
    out = []
    for t in times:
        i0 = round((t - step / 2 - t_first) * FPS)
        i1 = round((t + step / 2 - t_first) * FPS)
        i0, i1 = max(0, i0), min(len(pos) - 1, i1)
        out.append(classify(pos[i0:i1 + 1]) if i1 > i0 else Mark("still", 0.0, 0.0))
    return out


# ---- drawing ----------------------------------------------------------------------------------

def _head(d: ImageDraw.ImageDraw, x0, y0, x1, y1, color, size):
    ang = np.arctan2(y1 - y0, x1 - x0)
    pts = [(x1, y1), (x1 - size * np.cos(ang - 0.5), y1 - size * np.sin(ang - 0.5)),
           (x1 - size * np.cos(ang + 0.5), y1 - size * np.sin(ang + 0.5))]
    d.polygon(pts, fill=color)


def draw(img: Image.Image, mark: Mark) -> Image.Image:
    """Draw the mark at the tile's center (white halo so it reads on any background)."""
    img = img.copy()
    d = ImageDraw.Draw(img)
    w, h = img.size
    cx, cy, r = w / 2, h / 2, 0.38 * min(w, h)
    lw = max(3, round(min(w, h) / 45))
    head = lw * 3
    if mark.kind == "still":
        k = lw + 4
        d.ellipse((cx - k, cy - k, cx + k, cy + k), outline=(255, 255, 255), width=lw + 2)
        d.ellipse((cx - k, cy - k, cx + k, cy + k), outline=(60, 60, 60), width=max(1, lw - 1))
        return img
    if mark.kind == "back_and_forth":
        ex, ey = mark.dx * r, mark.dy * r
        ends = [(cx - ex, cy - ey), (cx + ex, cy + ey)]
        for color, width, hs in (((255, 255, 255), lw + 4, head + 4), (BACK_COLOR, lw, head)):
            d.line((*ends[0], *ends[1]), fill=color, width=width)
            _head(d, *ends[1], *ends[0], color, hs)
            _head(d, *ends[0], *ends[1], color, hs)
        return img
    color = {"up": UP, "down": DOWN, "sideways": SIDEWAYS}[mark.kind]
    x1, y1 = cx + mark.dx * r, cy + mark.dy * r
    for c, width, hs in (((255, 255, 255), lw + 4, head + 4), (color, lw, head)):
        d.line((cx, cy, x1, y1), fill=c, width=width)
        _head(d, cx, cy, x1, y1, c, hs)
    return img
