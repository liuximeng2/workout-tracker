"""Provider smoke test: which vision models work, what an image costs in tokens, $ and time.

    uv run python -m agents.providers.smoke_test [--models sail:moonshotai/Kimi-K3.1-Pro,...]

For each vision model it sends four probes from session_01 around the first bench-press set
(ground truth: rest until 180.0 s, exercising 180.0-222.9 s, setup from 222.9 s; 75 lb = 25 lb per side):

  text      the frame prompt without an image          -> baseline prompt tokens
  frame480  one frame (t = 200 s) at 480 px long side  -> tokens per small image
  frame960  the same frame at 960 px (native proxy)    -> tokens per large image
  sheet     4x4 contact sheet, 16 frames 166-241 s      -> tokens per sheet + per-tile activity accuracy

Writes runs/smoke_<time>/results.json and the images it sent.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from agents.env.frames import clock, contact_sheet, extract_frame, resize_long_side, to_data_url
from agents.providers import REPO_ROOT, chat, max_images, price, vision_models

SESSION = "session_01"
FRAME_T = 200.0
SHEET_TIMES = [166.0 + 5 * i for i in range(16)]  # 166 ... 241 s


def truth(t: float) -> str:
    return "rest" if t < 180.037 else "exercising" if t < 222.904 else "setup"


FRAME_PROMPT = (
    "This is a frame from first-person video recorded by smart glasses worn by a person in a gym. "
    "Reply with JSON only, no prose: {\"activity\": \"exercising\" | \"setup\" | \"rest\", "
    "\"exercise\": string or null, \"equipment\": string or null, \"weight_readable\": true | false, "
    "\"weight_lb\": number or null, \"what_you_see\": short string}. "
    "setup = handling equipment to prepare a set (loading plates, picking up weights); "
    "rest = anything else that isn't performing reps."
)
SHEET_PROMPT = (
    "This image is a contact sheet: 16 frames from first-person smart-glasses video in a gym, in time order, "
    "left to right then top to bottom. Each frame is labeled with its time (m:ss.s) in the top-left corner. "
    "Reply with JSON only, no prose: {\"tiles\": [{\"time\": \"m:ss.s\", \"activity\": \"exercising\" | \"setup\" | "
    "\"rest\"} for each of the 16 frames], \"exercise\": string or null}. "
    "exercising = performing reps; setup = handling equipment to prepare a set (loading plates, picking up "
    "weights); rest = anything else."
)


def _json(text: str) -> Any:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _msg(prompt: str, image_url: str | None) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if image_url:
        content.append({"type": "image_url", "image_url": {"url": image_url}})
    return [{"role": "user", "content": content}]


def probe_model(provider: str, model: str, images: dict[str, str], **gen: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"provider": provider, "model": model, "max_images": max_images(provider, model),
                           "price_per_m": price(provider, model), "probes": {}}
    probes = {
        "text": (FRAME_PROMPT, None),
        "text_sheet": (SHEET_PROMPT, None),
        "frame480": (FRAME_PROMPT, images["frame480"]),
        "frame960": (FRAME_PROMPT, images["frame960"]),
        "sheet": (SHEET_PROMPT, images["sheet"]),
    }
    for name, (prompt, img) in probes.items():
        try:
            r = chat(provider, model, _msg(prompt, img), **gen)
            rec = r.to_dict()
            rec["parsed"] = _json(r.text)
        except Exception as e:  # keep going: one failing probe shouldn't hide the others
            rec = {"error": f"{type(e).__name__}: {str(e)[:400]}"}
        out["probes"][name] = rec
    p = out["probes"]
    ok = lambda k: "error" not in p[k]  # noqa: E731
    if ok("text") and ok("frame480"):
        out["tokens_frame480"] = p["frame480"]["input_tokens"] - p["text"]["input_tokens"]
    if ok("text") and ok("frame960"):
        out["tokens_frame960"] = p["frame960"]["input_tokens"] - p["text"]["input_tokens"]
    if ok("text_sheet") and ok("sheet"):
        out["tokens_sheet"] = p["sheet"]["input_tokens"] - p["text_sheet"]["input_tokens"]
        tiles = ((p["sheet"].get("parsed") or {}).get("tiles")) or []
        if tiles:
            pred = [str(t.get("activity", "")).lower() for t in tiles[:16]]
            gt = [truth(t) for t in SHEET_TIMES]
            out["sheet_tiles_returned"] = len(tiles)
            out["sheet_tile_accuracy"] = sum(a == b for a, b in zip(pred, gt)) / 16
            out["sheet_exercising_accuracy"] = sum(
                (a == "exercising") == (b == "exercising") for a, b in zip(pred, gt)) / 16
    return out


def pct(r: dict[str, Any], key: str) -> str:
    return "-" if key not in r else f"{100 * r[key]:.0f}%"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", help="comma-separated provider:model (default: every vision model, see below)")
    ap.add_argument("--max-tokens", type=int, default=3000)
    ap.add_argument("--reasoning-effort", help="passed as reasoning_effort (e.g. none, low, medium, high)")
    ap.add_argument("--skip", default="Qwen/Qwen3.6-35B-A3B", help="comma-separated model ids to skip (default: flex-only)")
    args = ap.parse_args()

    if args.models:
        targets = [tuple(m.split(":", 1)) for m in args.models.split(",")]
    else:
        skip = set(args.skip.split(",")) if args.skip else set()
        targets = [(p, m) for p in ("sail", "fireworks") for m in vision_models(p) if m not in skip]

    run_dir = REPO_ROOT / "runs" / f"smoke_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True)
    frame = extract_frame(SESSION, FRAME_T)
    imgs = {
        "frame480": resize_long_side(frame, 480),
        "frame960": resize_long_side(frame, 960),
        "sheet": contact_sheet(SESSION, SHEET_TIMES, cols=4, tile_long_side=320),
    }
    for k, im in imgs.items():
        im.save(run_dir / f"{k}.jpg", quality=85)
    urls = {k: to_data_url(im) for k, im in imgs.items()}
    print(f"{len(targets)} models · images: " + ", ".join(f"{k} {im.size[0]}x{im.size[1]}" for k, im in imgs.items()))

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=8) as pool:
        gen = {"max_tokens": args.max_tokens}
        if args.reasoning_effort:
            gen["reasoning_effort"] = args.reasoning_effort
        results = list(pool.map(lambda pm: probe_model(pm[0], pm[1], urls, **gen), targets))
    meta = {"session": SESSION, "frame_t": FRAME_T, "sheet_times": SHEET_TIMES,
            "sheet_truth": [truth(t) for t in SHEET_TIMES], "image_sizes": {k: im.size for k, im in imgs.items()},
            "wall_s": time.perf_counter() - t0, "max_tokens": args.max_tokens,
            "reasoning_effort": args.reasoning_effort}
    (run_dir / "results.json").write_text(json.dumps({"meta": meta, "results": results}, indent=2, default=str))

    print(f"\n{'provider:model':<52} {'outSht':>6} {'tok480':>6} {'tok960':>6} {'tokSht':>6} {'lat960':>6} {'latSht':>6} "
          f"{'$/sheet':>8} {'tiles':>5} {'exAcc':>5}  frame960 answer")
    for r in results:
        p = r["probes"]
        lat = lambda k: f"{p[k]['latency_s']:.1f}" if "error" not in p[k] else "ERR"  # noqa: E731
        cost = p["sheet"].get("cost_usd") if "error" not in p["sheet"] else None
        ans = p["frame960"].get("parsed") if "error" not in p["frame960"] else p["frame960"]["error"][:60]
        if isinstance(ans, dict):
            ans = f"{ans.get('activity')} · {ans.get('exercise')} · {ans.get('weight_lb')} lb"
        osh = p["sheet"].get("output_tokens", "-") if "error" not in p["sheet"] else "ERR"
        print(f"{r['provider'] + ':' + r['model']:<52} {osh:>6} {r.get('tokens_frame480', '-'):>6} {r.get('tokens_frame960', '-'):>6} "
              f"{r.get('tokens_sheet', '-'):>6} {lat('frame960'):>6} {lat('sheet'):>6} "
              f"{'-' if cost is None else f'{cost:.4f}':>8} "
              f"{pct(r, 'sheet_tile_accuracy'):>5} {pct(r, 'sheet_exercising_accuracy'):>5}  {ans}")
    print(f"\nwall {meta['wall_s']:.0f}s · wrote {run_dir / 'results.json'}")


if __name__ == "__main__":
    main()
