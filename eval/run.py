"""Run an experiment: one config × sessions × repeats -> predictions, traces, metrics.

    uv run python -m eval.run configs/<name>.yaml [--sessions a,b] [--repeats N] [--name suffix]

Output in runs/<YYYYmmdd_HHMMSS>_<name>/:
    config.yaml                 the resolved config + ENV_VERSION + git commit
    rep<k>/predictions/*.json   final logs           (rep1/ ... one folder per repeat)
    rep<k>/traces/*.jsonl       episode traces
    rep<k>/images/<session>/    every image sent to the model
    rep<k>/metrics.json         accuracy (eval/score.py) + efficiency and strategy (eval/efficiency.py)
    rep<k>/viz/index.html       trajectory viewer (eval/viz.py)
    metrics.json                headline numbers per repeat, and their mean / min / max

Config (YAML):
    name: kimi_k3_v1
    policy: llm                 # llm | single_pass | video_windows | windowed | oracle (testing only: copies the ground truth)
    llm: {provider: fireworks, model: accounts/fireworks/models/kimi-k3, reasoning_effort: low, max_images: 12}
    budget: {usd: 1.0, steps: 40, wall_s: 600}     # any subset; omit for a free run
    tools: [...]                # optional; default all tools
    sessions: all               # or a list of session ids
    repeats: 1
    concurrency: 4              # episodes running at once (they share the CPU for decoding: use 1 when
                                # tool time matters, e.g. the single-pass baseline)
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from agents.env import ALL_TOOLS, ENV_VERSION, Budget, Environment, ScriptedPolicy, run_episode
from agents.env.environment import git_commit
from agents.env.scripted import oracle_plan

from . import efficiency as E
from . import viz
from .score import DEFAULT_GT, REPO_ROOT, load_ground_truth, score

KNOWN_KEYS = {"name", "policy", "llm", "single_pass", "video_windows", "windowed", "budget", "tools", "sessions", "repeats",
              "concurrency", "description"}


def load_config(path: Path) -> dict[str, Any]:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    unknown = set(cfg) - KNOWN_KEYS
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    cfg.setdefault("name", Path(path).stem)
    cfg.setdefault("policy", "llm")
    cfg.setdefault("budget", {})
    cfg.setdefault("tools", list(ALL_TOOLS))
    cfg.setdefault("sessions", "all")
    cfg.setdefault("repeats", 1)
    cfg.setdefault("concurrency", 4)
    return cfg


def make_policy(cfg: dict[str, Any], gt_log: dict[str, Any]):
    kind = cfg["policy"]
    if kind == "llm":
        from agents.env.llm_policy import LLMConfig, LLMPolicy
        return LLMPolicy(LLMConfig(**cfg["llm"]))
    if kind == "single_pass":
        from agents.single_pass import SinglePassPolicy
        return SinglePassPolicy(**(cfg.get("single_pass") or {}))
    if kind == "video_windows":
        from agents.video_windows import VideoWindowPolicy
        return VideoWindowPolicy(**(cfg.get("video_windows") or {}))
    if kind == "windowed":
        from agents.windowed import WindowedPolicy
        return WindowedPolicy(**(cfg.get("windowed") or {}))
    if kind == "oracle":
        p = ScriptedPolicy(oracle_plan(gt_log))
        p.name = "oracle"
        return p
    raise ValueError(f"unknown policy {kind!r}")


def run_session(cfg: dict[str, Any], sid: str, gt_log: dict[str, Any], rep_dir: Path) -> dict[str, Any]:
    env = Environment(sid, budget=Budget(**cfg["budget"]), run_dir=rep_dir, tools=cfg["tools"])
    try:
        log = run_episode(env, make_policy(cfg, gt_log), {"run": cfg["name"]})
    except Exception as e:  # noqa: BLE001 - one broken episode shouldn't lose the others
        env.trace.event("crash", error=f"{type(e).__name__}: {e}", traceback=traceback.format_exc())
        log = env.end("crash")
    (rep_dir / "predictions").mkdir(parents=True, exist_ok=True)
    (rep_dir / "predictions" / f"{sid}.json").write_text(json.dumps(log, indent=2))
    return {"efficiency": E.episode_efficiency(env.trace.events),
            "strategy": E.episode_strategy(env.trace.events, gt_log)}


def headline(acc: dict[str, Any], eff: dict[str, Any]) -> dict[str, Any]:
    f, seg = acc["fields"], acc["segmentation"]
    per = eff["per_session_mean"]
    st = eff.get("strategy", {})
    return {
        "label_acc": seg["accuracy"], "exercising_f1": seg["per_label"]["exercising"]["f1"],
        "set_f1": acc["sets"]["f1"], "exercise_score": f["exercise"]["selective_score"],
        "exercise_family_score": f["exercise_family"]["selective_score"],
        "weight_score": f["weight"]["selective_score"], "reps_score": f["reps"]["selective_score"],
        "log_acc": acc["log_accuracy"],
        "usd_per_session": per["usd"], "unpriced_calls": eff["total"]["usd_unknown_calls"],
        "median_wall_s": eff["median_wall_s"], "mean_wall_s": per["wall_s"], "calls_per_session": per["steps"],
        "frames_per_session": per["frames_viewed"], "set_coverage": st.get("set_coverage"),
        "wasted_looks": st.get("wasted_looks"),
    }


def run(cfg: dict[str, Any], out_root: Path = REPO_ROOT / "runs") -> Path:
    truth = load_ground_truth(DEFAULT_GT)
    sessions = sorted(truth) if cfg["sessions"] == "all" else list(cfg["sessions"])
    missing = [s for s in sessions if s not in truth]
    if missing:
        raise ValueError(f"no complete ground truth for {missing}")
    run_dir = out_root / f"{datetime.now():%Y%m%d_%H%M%S}_{cfg['name']}"
    run_dir.mkdir(parents=True)
    meta = {**cfg, "sessions": sessions, "env_version": ENV_VERSION, "git_commit": git_commit(),
            "started": datetime.now().isoformat(timespec="seconds")}
    (run_dir / "config.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))

    reps = []
    for r in range(1, cfg["repeats"] + 1):
        rep_dir = run_dir / f"rep{r}"
        with ThreadPoolExecutor(max_workers=cfg["concurrency"]) as pool:
            per = dict(zip(sessions, pool.map(lambda s: run_session(cfg, s, truth[s][0], rep_dir), sessions)))
        preds = {s: json.loads((rep_dir / "predictions" / f"{s}.json").read_text()) for s in sessions}
        acc = score(truth, preds, sessions)
        eff = {"per_session": per, "pooled": E.pool(per)}
        (rep_dir / "metrics.json").write_text(json.dumps({"accuracy": acc, "efficiency": eff}, indent=2, default=str))
        reps.append(headline(acc["pooled"], eff["pooled"]))
        print(f"[{cfg['name']}] repeat {r}/{cfg['repeats']} done: " + _fmt(reps[-1]), flush=True)

    keys = reps[0].keys()
    agg = {}
    for k in keys:
        vals = [x[k] for x in reps if isinstance(x[k], (int, float))]
        agg[k] = {"mean": statistics.fmean(vals), "min": min(vals), "max": max(vals)} if vals else None
    (run_dir / "metrics.json").write_text(json.dumps({"config": meta, "repeats": reps, "aggregate": agg},
                                                     indent=2, default=str))
    viz.build(run_dir)
    print(f"wrote {run_dir} (trajectories: {run_dir}/rep1/viz/index.html)")
    return run_dir


def _fmt(h: dict[str, Any]) -> str:
    p = lambda v: "-" if v is None else f"{100 * v:.0f}%"  # noqa: E731
    s = lambda v: "-" if v is None else f"{v:+.2f}"  # noqa: E731
    return (f"label {p(h['label_acc'])} · set F1 {p(h['set_f1'])} · exercise {s(h['exercise_score'])} · "
            f"weight {s(h['weight_score'])} · log {p(h['log_acc'])} · ${h['usd_per_session']:.3f}/session · "
            f"median {h['median_wall_s']:.0f}s · coverage {p(h['set_coverage'])}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", type=Path)
    ap.add_argument("--sessions", help="comma-separated; overrides the config")
    ap.add_argument("--repeats", type=int)
    ap.add_argument("--name", help="appended to the run name")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    if args.sessions:
        cfg["sessions"] = args.sessions.split(",")
    if args.repeats:
        cfg["repeats"] = args.repeats
    if args.name:
        cfg["name"] = f"{cfg['name']}_{args.name}"
    run(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
