"""On-demand frame decoding for the agent's viewing tools.

Times are seconds on the stitched session timeline (the annotation timeline). Frames are decoded with
ffmpeg at the requested time, snapped to the nearest video frame:

- proxy frames (data/proxies/<session>.mp4, 30 fps, <= 960 px) for view_frame and contact_sheet;
- source frames (the original clip, 1440x1920 Ray-Ban / 1920x1080 YouTube) for zoom, mapped through
  data/sessions.json exactly like data/scripts/make_proxies.py does.

A small in-memory LRU cache makes re-visits cheap. Decoding time counts as tool time in the trace.

`window_frame` adds a disk cache (data/cache/frames/) for the windowed experiment, which shows the same
frames to many runs: built ahead with data/scripts/build_frame_cache.py, or filled on first use. It is
internal to the harness: the agent gets the same images either way, only sooner.
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import subprocess
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from threading import BoundedSemaphore, Lock

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
PROXY_DIR = DATA_DIR / "proxies"
RAW_DIR = DATA_DIR / "raw_recorded_data"
PROXY_FPS = 30.0
DECODE_WORKERS = 8
# ffmpeg processes running at once across the whole process (all episodes): more than the cores only thrash.
FFMPEG_SLOTS = BoundedSemaphore(max(2, os.cpu_count() or 4))


# ---- session manifest -------------------------------------------------------------------------

@dataclass(frozen=True)
class Clip:
    path: Path
    session_offset_s: float  # where the clip starts on the session timeline
    duration_s: float
    start_s: float           # where the clip starts inside its source file
    width: int               # source size as displayed
    height: int


@dataclass(frozen=True)
class SessionVideo:
    session_id: str
    duration_s: float
    clips: tuple[Clip, ...]

    @property
    def proxy(self) -> Path:
        return PROXY_DIR / f"{self.session_id}.mp4"


@cache
def session_video(session_id: str) -> SessionVideo:
    manifest = json.loads((DATA_DIR / "sessions.json").read_text(encoding="utf-8"))
    entry = next((s for s in manifest if s["session_id"] == session_id), None)
    if entry is None:
        raise KeyError(f"unknown session {session_id!r}")
    clips = tuple(
        Clip(
            path=DATA_DIR / c["path"] if "path" in c else RAW_DIR / c["file"],
            session_offset_s=float(c["session_offset_s"]),
            duration_s=float(c["duration_s"]),
            start_s=float(c.get("start_s", 0.0)),
            width=int(c["width"]),
            height=int(c["height"]),
        )
        for c in entry["clips"]
    )
    duration = float(entry.get("duration_s") or sum(c.duration_s for c in clips))
    return SessionVideo(session_id, duration, clips)


def proxy_duration(session_id: str) -> float:
    return _probe_duration(session_video(session_id).proxy)


@cache
def proxy_size(session_id: str) -> tuple[int, int]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", str(session_video(session_id).proxy)],
                         check=True, capture_output=True, text=True).stdout
    w, h = out.strip().split(",")[:2]
    return int(w), int(h)


def viewable_until(session_id: str) -> float:
    """Frames can be requested up to here: the shorter of the manifest duration (= the annotation's, the
    timeline the agent labels) and the proxy video, which can differ by a few milliseconds."""
    return min(session_video(session_id).duration_s, proxy_duration(session_id))


@cache
def _probe_duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         check=True, capture_output=True, text=True).stdout
    return float(out.strip())


# ---- decoding ---------------------------------------------------------------------------------

def _decode(path: Path, t: float) -> Image.Image:
    with FFMPEG_SLOTS:
        out = _ffmpeg_frame(path, t)
    if not out:
        raise ValueError(f"no frame at {t:.3f}s in {path.name}")
    return Image.open(io.BytesIO(out)).convert("RGB")


def _ffmpeg_frame(path: Path, t: float) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(path),
         "-frames:v", "1", "-f", "image2pipe", "-vcodec", "bmp", "-"],
        check=True, capture_output=True,
    ).stdout


class _LRU:
    def __init__(self, size: int) -> None:
        self.size, self.items, self.lock = size, OrderedDict(), Lock()

    def get(self, key):
        with self.lock:
            if key in self.items:
                self.items.move_to_end(key)
                return self.items[key]
        return None

    def put(self, key, value) -> None:
        with self.lock:
            self.items[key] = value
            self.items.move_to_end(key)
            while len(self.items) > self.size:
                self.items.popitem(last=False)


_cache = _LRU(160)  # ~160 proxy frames (~2 MB each)


def snap(t: float, duration: float) -> float:
    """Clamp to the session and snap to the nearest proxy frame."""
    last = max(0.0, duration - 1.0 / PROXY_FPS)
    return round(min(max(0.0, t), last) * PROXY_FPS) / PROXY_FPS


def clip_at(session_id: str, t: float) -> Clip:
    sv = session_video(session_id)
    return next((c for c in sv.clips if c.session_offset_s <= t < c.session_offset_s + c.duration_s), sv.clips[-1])


def content_box(session_id: str, t: float) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of the picture inside the proxy frame at t.

    make_proxies.py scales each clip to fit the proxy size and pads it, centered, with black bars
    (YouTube 16:9 in a 4:3 proxy). Cropping the bars saves tokens and makes a box drawn on what the agent
    sees mean the same region of the original video (zoom)."""
    pw, ph = proxy_size(session_id)
    c = clip_at(session_id, t)
    scale = min(pw / c.width, ph / c.height)
    iw, ih = c.width * scale, c.height * scale
    ox, oy = math.ceil((pw - iw) / 2), math.ceil((ph - ih) / 2)
    return ox, oy, pw - ox, ph - oy


def proxy_frame(session_id: str, t: float) -> Image.Image:
    """The picture at time t (black padding removed), at proxy resolution."""
    sv = session_video(session_id)
    t = snap(t, viewable_until(session_id))
    key = ("proxy", session_id, round(t * PROXY_FPS))
    img = _cache.get(key)
    if img is None:
        img = _decode(sv.proxy, t).crop(content_box(session_id, t))
        _cache.put(key, img)
    return img


def proxy_frames(session_id: str, times: list[float]) -> list[Image.Image]:
    with ThreadPoolExecutor(max_workers=DECODE_WORKERS) as pool:
        return list(pool.map(lambda t: proxy_frame(session_id, t), times))


FRAME_CACHE_DIR = DATA_DIR / "cache" / "frames"


def window_frame(session_id: str, t: float, long_side: int) -> Image.Image:
    """proxy_frame(t) resized to long_side, through the disk cache (always returned as read from the cache
    file, so a cache hit and a miss give identical pixels)."""
    t = snap(t, viewable_until(session_id))
    path = FRAME_CACHE_DIR / session_id / str(long_side) / f"{round(t * PROXY_FPS):07d}.jpg"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{id(path)}.tmp")
        resize_long_side(proxy_frame(session_id, t), long_side).save(tmp, "JPEG", quality=95)
        os.replace(tmp, path)
    with Image.open(path) as im:
        return im.convert("RGB")


def window_frames(session_id: str, times: list[float], long_side: int) -> list[Image.Image]:
    with ThreadPoolExecutor(max_workers=DECODE_WORKERS) as pool:
        return list(pool.map(lambda t: window_frame(session_id, t, long_side), times))


def source_frame(session_id: str, t: float) -> Image.Image:
    """Full-resolution frame from the original clip containing time t."""
    t = snap(t, viewable_until(session_id))
    clip = clip_at(session_id, t)
    local = min(t - clip.session_offset_s, max(0.0, clip.duration_s - 0.05))
    if not clip.path.exists():
        raise FileNotFoundError(f"source video missing: {clip.path}")
    return _decode(clip.path, clip.start_s + local)


# ---- rendering --------------------------------------------------------------------------------

def resize_long_side(img: Image.Image, long_side: int) -> Image.Image:
    w, h = img.size
    s = long_side / max(w, h)
    return img if s >= 1 else img.resize((max(1, round(w * s)), max(1, round(h * s))), Image.LANCZOS)


@cache
def _font(size: int) -> ImageFont.ImageFont:
    for name in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def label(img: Image.Image, text: str) -> Image.Image:
    """Burn a label into the top-left corner (white on a dark box)."""
    img = img.copy()
    d = ImageDraw.Draw(img)
    size = max(11, min(img.size) // 12)
    f = _font(size)
    x0, y0, x1, y1 = d.textbbox((0, 0), text, font=f)
    pad = max(2, size // 4)
    d.rectangle((0, 0, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), fill=(0, 0, 0))
    d.text((pad - x0, pad - y0), text, font=f, fill=(255, 255, 255))
    return img


def tile(images: list[Image.Image], cols: int, gap: int = 4) -> Image.Image:
    tw = max(im.size[0] for im in images)
    th = max(im.size[1] for im in images)
    rows = -(-len(images) // cols)
    sheet = Image.new("RGB", (cols * tw + (cols - 1) * gap, rows * th + (rows - 1) * gap), (255, 255, 255))
    for i, im in enumerate(images):
        r, c = divmod(i, cols)
        sheet.paste(im, (c * (tw + gap), r * (th + gap)))
    return sheet


def to_jpeg(img: Image.Image, quality: int = 85) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def to_data_url(img: Image.Image, quality: int = 85) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(to_jpeg(img, quality)).decode()

