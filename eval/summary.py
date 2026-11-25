"""Compare runs: one row per run (mean over repeats), accuracy next to cost and time.

    uv run python -m eval.summary                 # every run in runs/ that has a metrics.json
    uv run python -m eval.summary runs/2026*_kimi*
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .score import REPO_ROOT

COLS = [
    ("label_acc", "lblAcc", "pct"), ("set_f1", "setF1", "pct"), ("exercise_score", "exSel", "sel"),
    ("weight_score", "wSel", "sel"), ("log_acc", "logAcc", "pct"), ("usd_per_session", "$/sess", "usd"),
    ("median_wall_s", "wall", "s"), ("calls_per_session", "calls", "n"), ("frames_per_session", "frames", "n"),
    ("set_coverage", "cover", "pct"), ("wasted_looks", "wasted", "pct"),
]


def _fmt(v, kind: str) -> str:
    if v is None:
        return "-"
    return {"pct": f"{100 * v:.0f}%", "sel": f"{v:+.2f}", "usd": f"{v:.3f}", "s": f"{v:.0f}s", "n": f"{v:.0f}"}[kind]


def rows(paths: list[Path]) -> list[tuple[str, int, dict]]:
    out = []
    for p in paths:
        m = p / "metrics.json"
        if not m.exists():
            continue
        doc = json.loads(m.read_text())
        if "aggregate" not in doc:
            continue
        agg = {k: (v or {}).get("mean") for k, v in doc["aggregate"].items()}
        out.append((p.name, len(doc["repeats"]), agg))
    return out


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    paths = [Path(a) for a in args] if args else sorted((REPO_ROOT / "runs").iterdir())
    table = rows([p for p in paths if p.is_dir()])
    if not table:
        print("no runs with metrics.json")
        return 1
    w = max(len(n) for n, _, _ in table)
    print(f"{'run':<{w}} {'reps':>4} " + " ".join(f"{c[1]:>7}" for c in COLS))
    for name, n, agg in table:
        print(f"{name:<{w}} {n:>4} " + " ".join(f"{_fmt(agg.get(k), kind):>7}" for k, _, kind in COLS))
    print("Means over repeats. Sel = selective score (-1..1); $/sess and wall are per session (wall = median).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
