"""Trivial predictions built from the ground truth, to sanity-check the scorer (not real agents).

    uv run python -m eval.baselines            # writes runs/baseline_<name>/predictions/<session>.json

  gt                   the ground truth itself                      -> every metric is perfect
  all_rest             one `rest` segment, no sets                  -> label accuracy = share of rest, 0 sets
  gt_segments_abstain  true segments and sets, every field null     -> perfect detection, selective score 0
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any, Callable

from .score import DEFAULT_GT, REPO_ROOT, load_ground_truth


def gt(log: dict[str, Any], duration: float) -> dict[str, Any]:
    out = copy.deepcopy(log)
    out["source"] = "baseline_gt"
    return out


def all_rest(log: dict[str, Any], duration: float) -> dict[str, Any]:
    return {"schema_version": 1, "session_id": log["session_id"], "source": "baseline_all_rest",
            "segments": [{"start": 0.0, "end": duration, "label": "rest"}], "sets": []}


def gt_segments_abstain(log: dict[str, Any], duration: float) -> dict[str, Any]:
    out = gt(log, duration)
    out["source"] = "baseline_gt_segments_abstain"
    for s in out["sets"]:
        s.update(exercise=None, exercise_type_id=None, weight=None, reps=None)
    return out


BASELINES: dict[str, Callable[[dict[str, Any], float], dict[str, Any]]] = {
    "gt": gt, "all_rest": all_rest, "gt_segments_abstain": gt_segments_abstain,
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gt", type=Path, default=DEFAULT_GT)
    ap.add_argument("--runs", type=Path, default=REPO_ROOT / "runs")
    ap.add_argument("names", nargs="*", help=f"any of {', '.join(BASELINES)} (default: all)")
    args = ap.parse_args()
    unknown = [n for n in args.names if n not in BASELINES]
    if unknown:
        ap.error(f"unknown baseline(s): {', '.join(unknown)}")
    truth = load_ground_truth(args.gt)
    for name in args.names or BASELINES:
        out_dir = args.runs / f"baseline_{name}" / "predictions"
        out_dir.mkdir(parents=True, exist_ok=True)
        for sid, (log, duration) in truth.items():
            (out_dir / f"{sid}.json").write_text(json.dumps(BASELINES[name](log, duration), indent=2))
        print(f"{name}: {len(truth)} sessions -> {out_dir}")


if __name__ == "__main__":
    main()
