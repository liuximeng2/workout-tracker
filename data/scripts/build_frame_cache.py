"""Pre-decode the windowed experiment's frames into the disk cache (data/cache/frames/), so runs only read them.

    uv run python data/scripts/build_frame_cache.py --fps 2 --long-side 320 [--sessions a,b] [--workers 12]

Frames are taken on the grid t = k / fps (every window start is a multiple of 1 / fps), exactly as
agents.env.frames.window_frame would decode them on demand.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from agents.env import frames as F  # noqa: E402


def _chunk(args: tuple[str, list[float], int]) -> int:
    sid, times, side = args
    n = 0
    for t in times:
        try:
            F.window_frame(sid, t, side)
            n += 1
        except ValueError:  # past the last decodable frame; windows never ask for it either
            pass
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--long-side", type=int, default=320)
    ap.add_argument("--sessions", help="comma-separated; default all in data/sessions.json")
    ap.add_argument("--workers", type=int, default=12)
    a = ap.parse_args()
    sids = a.sessions.split(",") if a.sessions else [s["session_id"] for s in json.loads(
        (F.DATA_DIR / "sessions.json").read_text())]
    jobs = []
    for sid in sids:
        end = F.viewable_until(sid)
        times = [k / a.fps for k in range(int(end * a.fps) + 1)]
        jobs += [(sid, times[i:i + 200], a.long_side) for i in range(0, len(times), 200)]
    t0, done = time.time(), 0
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        for n in pool.map(_chunk, jobs):
            done += n
    print(f"{done} frames for {len(sids)} sessions in {time.time() - t0:.0f}s -> {F.FRAME_CACHE_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
