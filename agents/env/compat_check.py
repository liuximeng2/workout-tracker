"""M2 compatibility check: short real episodes per model; does tool calling + images work, and how well.

    uv run python -m agents.env.compat_check [--session yt_aawbyS0vPhI_p1] [--models provider:model,...]

Writes runs/compat_<time>/ (traces, images, predictions, results.json) and prints one row per model.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from eval.score import DEFAULT_GT, load_ground_truth, score

from . import Budget, Environment, run_episode
from .llm_policy import LLMConfig, LLMPolicy
from .frames import REPO_ROOT

DEFAULT_MODELS = [
    "fireworks:accounts/fireworks/models/kimi-k3",
    "sail:moonshotai/Kimi-K3.1-Pro",
    "fireworks:accounts/fireworks/models/ember-1",
    "fireworks:accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast",
]


def run_one(spec: str, session: str, budget: Budget, run_dir, gt) -> dict[str, Any]:
    provider, model = spec.split(":", 1)
    sub = run_dir / model.split("/")[-1]
    env = Environment(session, budget=budget, run_dir=sub)
    try:
        log = run_episode(env, LLMPolicy(LLMConfig(provider=provider, model=model)), {"check": "compat"})
    except Exception as e:  # noqa: BLE001
        return {"model": spec, "crash": f"{type(e).__name__}: {e}"}
    (sub / "predictions").mkdir(parents=True, exist_ok=True)
    (sub / "predictions" / f"{session}.json").write_text(json.dumps(log, indent=2))
    ev = env.trace.events
    tools = Counter(e["name"] for e in ev if e["kind"] == "tool_call")
    errors = [e["result"] for e in ev if e["kind"] == "tool_call" and e["error"]]
    model_errors = [e["error"] for e in ev if e["kind"] == "model_error"]
    res = score({session: gt[session]}, {session: log}, [session])["per_session"][session]
    return {
        "model": spec, "stop": env.stop_reason, "totals": env.meter.totals(), "tools": dict(tools),
        "tool_errors": errors, "model_errors": model_errors, "n_sets": len(log["sets"]),
        "label_acc": res["segmentation"]["accuracy"], "set_f1": res["sets"]["f1"],
        "exercise_score": res["fields"]["exercise"]["selective_score"],
        "weight_score": res["fields"]["weight"]["selective_score"], "log_acc": res["log_accuracy"],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", default="yt_aawbyS0vPhI_p1")
    ap.add_argument("--models", default=",".join(DEFAULT_MODELS))
    ap.add_argument("--steps", type=int, default=12)
    ap.add_argument("--usd", type=float, default=0.5)
    ap.add_argument("--wall", type=float, default=300)
    args = ap.parse_args()

    run_dir = REPO_ROOT / "runs" / f"compat_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True)
    gt = load_ground_truth(DEFAULT_GT)
    budget = Budget(usd=args.usd, steps=args.steps, wall_s=args.wall)
    specs = args.models.split(",")
    with ThreadPoolExecutor(max_workers=len(specs)) as pool:
        rows = list(pool.map(lambda s: run_one(s, args.session, budget, run_dir, gt), specs))
    (run_dir / "results.json").write_text(json.dumps(rows, indent=2, default=str))

    f = lambda v, p=True: "-" if v is None else (f"{100 * v:.0f}%" if p else f"{v:+.2f}")  # noqa: E731
    print(f"{'model':<58} {'stop':<13} {'calls':>5} {'$':>6} {'wall':>5} {'model':>5} {'tool':>5} "
          f"{'tools used':<40} {'err':>3} {'sets':>4} {'lblAcc':>6} {'setF1':>5} {'exSel':>5} {'wSel':>5} {'logAcc':>6}")
    for r in rows:
        if "crash" in r:
            print(f"{r['model']:<58} CRASH {r['crash'][:200]}")
            continue
        t = r["totals"]
        tools = " ".join(f"{k}:{v}" for k, v in sorted(r["tools"].items()))
        print(f"{r['model']:<58} {r['stop']:<13} {t['steps']:>5} {t['usd']:>6.3f} {t['wall_s']:>5.0f} {t['model_s']:>5.0f} "
              f"{t['tool_s']:>5.1f} {tools[:40]:<40} {len(r['tool_errors']):>3} {r['n_sets']:>4} {f(r['label_acc']):>6} "
              f"{f(r['set_f1']):>5} {f(r['exercise_score'], False):>5} {f(r['weight_score'], False):>5} {f(r['log_acc']):>6}")
        for e in (r["model_errors"] + r["tool_errors"])[:3]:
            print(f"      ! {e[:180]}")
    print(f"\nwrote {run_dir}")


if __name__ == "__main__":
    main()
