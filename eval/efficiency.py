"""Efficiency and strategy metrics from an episode trace (PROJECT.md §6.2; docs/harness_plan.md).

Efficiency (trace only):
  cost, tokens, model calls, tool calls, wall-clock split into model / tool / overhead time,
  images and pixels sent, frames viewed (contact-sheet tiles, single frames, zooms), unique seconds viewed.
Strategy (trace + ground truth):
  set_coverage   share of true sets with >= COVER_MIN_FRAMES viewed timestamps inside the set
  wasted_looks   share of viewed timestamps that fall in true `rest`
  revisits       share of viewed timestamps within REVISIT_S of a timestamp viewed earlier
  first_look     per true set: episode time and cost when a viewed timestamp first fell inside it
"""

from __future__ import annotations

import bisect
from typing import Any

COVER_MIN_FRAMES = 3
REVISIT_S = 1.0
VIEW_KINDS = ("sheet", "frame", "zoom")


def _label_at(segments: list[dict[str, Any]]):
    segs = sorted(segments, key=lambda s: s["start"])
    starts = [s["start"] for s in segs]

    def at(t: float) -> str | None:
        i = bisect.bisect_right(starts, t) - 1
        if i < 0:
            return None
        return segs[i]["label"] if t < segs[i]["end"] or i == len(segs) - 1 else None
    return at


def views(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every viewed timestamp in order: {t (session time), at (episode time), cost (spent so far), kind}."""
    out, spent = [], 0.0
    for e in events:
        if e["kind"] == "model_call":
            spent += e.get("cost_usd") or 0.0
        elif e["kind"] == "tool_call" and not e.get("error"):
            for im in e.get("images") or []:
                for t in im.get("times") or []:
                    out.append({"t": t, "at": e["t"], "cost": spent, "kind": im["kind"]})
    return out


def episode_efficiency(events: list[dict[str, Any]]) -> dict[str, Any]:
    end = next((e for e in reversed(events) if e["kind"] == "episode_end"), None)
    totals = dict(end["totals"]) if end else {}
    tool_calls = [e for e in events if e["kind"] == "tool_call"]
    by_tool: dict[str, int] = {}
    for e in tool_calls:
        by_tool[e["name"]] = by_tool.get(e["name"], 0) + 1
    images = [im for e in tool_calls if not e.get("error") for im in (e.get("images") or [])]
    v = views(events)
    frames = {k: sum(len(im["times"]) for im in images if im["kind"] == k) for k in VIEW_KINDS}
    return {
        **totals,
        "stop_reason": end.get("stop_reason") if end else None,
        "tool_calls": len(tool_calls),
        "tool_errors": sum(1 for e in tool_calls if e.get("error")),
        "tool_calls_by_name": by_tool,
        "model_errors": sum(1 for e in events if e["kind"] == "model_error"),
        "retries": sum(len(e.get("attempts") or []) for e in events if e["kind"] == "model_call"),
        "retry_wait_s": sum(e.get("retry_wait_s") or 0.0 for e in events if e["kind"] == "model_call"),
        "images_sent": len(images),
        "megapixels_sent": sum(im["width"] * im["height"] for im in images) / 1e6,
        "frames_viewed": sum(frames.values()),
        "frames_by_kind": frames,
        "unique_seconds_viewed": len({int(x["t"]) for x in v}),
    }


def episode_strategy(events: list[dict[str, Any]], gt_log: dict[str, Any]) -> dict[str, Any]:
    v = views(events)
    sets = sorted(gt_log["sets"], key=lambda s: s["start"])
    label = _label_at(gt_log["segments"])
    covered, first = 0, []
    for s in sets:
        inside = [x for x in v if s["start"] <= x["t"] < s["end"]]
        if len(inside) >= COVER_MIN_FRAMES:
            covered += 1
        if inside:
            first.append({"set_id": s["set_id"], "at": inside[0]["at"], "cost": inside[0]["cost"]})
    seen: list[float] = []
    revisits = 0
    for x in v:
        i = bisect.bisect_left(seen, x["t"] - REVISIT_S)
        if i < len(seen) and seen[i] <= x["t"] + REVISIT_S:
            revisits += 1
        bisect.insort(seen, x["t"])
    wasted = sum(1 for x in v if label(x["t"]) == "rest")
    n = len(v)
    return {
        "n_true_sets": len(sets),
        "sets_covered": covered,
        "set_coverage": covered / len(sets) if sets else None,
        "sets_seen": len(first),
        "views": n,
        "wasted_looks": wasted / n if n else None,
        "revisits": revisits / n if n else None,
        "first_look": first,
        "mean_first_look_s": sum(f["at"] for f in first) / len(first) if first else None,
    }


SUM_KEYS = ("usd", "usd_unknown_calls", "steps", "wall_s", "model_s", "tool_s", "overhead_s", "input_tokens",
            "output_tokens", "reasoning_tokens", "cached_tokens", "tool_calls", "tool_errors", "model_errors", "retries",
            "retry_wait_s",
            "images_sent", "megapixels_sent", "frames_viewed", "unique_seconds_viewed")


def pool(per_session: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Totals and per-session means of efficiency; pooled ratios of strategy."""
    eff = [r["efficiency"] for r in per_session.values()]
    strat = [r["strategy"] for r in per_session.values() if r.get("strategy")]
    n = len(eff)
    totals = {k: sum(e.get(k) or 0 for e in eff) for k in SUM_KEYS}
    walls = sorted(e.get("wall_s") or 0 for e in eff)
    out: dict[str, Any] = {
        "sessions": n,
        "total": totals,
        "per_session_mean": {k: (totals[k] / n if n else None) for k in SUM_KEYS},
        "median_wall_s": (walls[n // 2] if n % 2 else (walls[n // 2 - 1] + walls[n // 2]) / 2) if n else None,
        "stop_reasons": {r: sum(1 for e in eff if e.get("stop_reason") == r) for r in {e.get("stop_reason") for e in eff}},
    }
    if strat:
        sets = sum(s["n_true_sets"] for s in strat)
        views_n = sum(s["views"] for s in strat)
        out["strategy"] = {
            "set_coverage": sum(s["sets_covered"] for s in strat) / sets if sets else None,
            "wasted_looks": sum((s["wasted_looks"] or 0) * s["views"] for s in strat) / views_n if views_n else None,
            "revisits": sum((s["revisits"] or 0) * s["views"] for s in strat) / views_n if views_n else None,
        }
    return out
