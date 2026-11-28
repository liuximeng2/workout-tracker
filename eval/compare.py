"""Compare runs on the same sessions: pooled metrics with session-bootstrap CIs, and paired differences.

    uv run python -m eval.compare video_w60=runs/<dir> sheets_w60=runs/<dir> ... [--pair video_w60:sheets_w60 ...]

For every run (all its rep<k>/ folders): set F1 at IoU 0.3 / 0.5 / 0.7, exact / family / reps scores, label
accuracy, input tokens of a window's first turn (windowed and video runs), $ per session, median wall-clock,
closer looks (vision-tool calls) per session, and the signed error of set starts and ends (matched sets).
CIs: 95% percentile bootstrap over sessions (the same resample for every rep; metrics pooled over the
resampled sessions, then averaged over reps). A pair "a:b" reports a - b on the same resamples.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics as st
from pathlib import Path
from typing import Any

from . import metrics as M
from .score import DEFAULT_GT, load_ground_truth, load_predictions

VISION = ("view_frame", "contact_sheet", "zoom")


def _session_rows(run: Path, truth: dict[str, Any]) -> list[dict[str, dict[str, Any]]]:
    """Per rep: session -> its tally, set counts at three IoU thresholds, boundary errors and efficiency."""
    reps = []
    for rep in sorted(run.glob("rep*")):
        if not (rep / "metrics.json").exists():
            continue
        preds = load_predictions(rep / "predictions")
        eff = json.loads((rep / "metrics.json").read_text())["efficiency"]["per_session"]
        rows = {}
        for sid, (gt_log, dur) in truth.items():
            if sid not in preds:
                continue
            tally, _ = M.score_session(gt_log, preds[sid], dur)
            g = sorted(gt_log["sets"], key=lambda s: s["start"])
            p = sorted(preds[sid].get("sets", []), key=lambda s: s["start"])
            m = {th: len(M.match_sets(g, p, th)) for th in (0.3, 0.5, 0.7)}
            errs = [(p[pi]["start"] - g[gi]["start"], p[pi]["end"] - g[gi]["end"]) for gi, pi, _ in M.match_sets(g, p)]
            rows[sid] = {"tally": tally, "n_gt": len(g), "n_pred": len(p), "matched": m, "errs": errs,
                         **_trace_stats(rep / "traces" / f"{sid}.jsonl"), "usd": eff[sid]["efficiency"]["usd"],
                         "wall": eff[sid]["efficiency"]["wall_s"]}
        reps.append(rows)
    return reps


def _trace_stats(path: Path) -> dict[str, Any]:
    first, looks = [], 0
    if path.exists():
        for line in path.open():
            e = json.loads(line)
            if e["kind"] == "model_call" and str(e.get("turn", "")).endswith(".1"):
                first.append(e["input_tokens"])
            elif e["kind"] == "tool_call" and e.get("name") in VISION:
                looks += 1
    return {"first_turn_tokens": first, "looks": looks}


def _pooled(rows: dict[str, dict[str, Any]], sids: list[str]) -> dict[str, float | None]:
    t = M.Tally()
    for s in sids:
        t.merge(rows[s]["tally"])
    s_ = t.summary()
    n = sum(rows[s]["n_gt"] + rows[s]["n_pred"] for s in sids)
    f1 = {th: (2 * sum(rows[s]["matched"][th] for s in sids) / n if n else None) for th in (0.3, 0.5, 0.7)}
    fl = s_["fields"]
    return {"f1_30": f1[0.3], "f1_50": f1[0.5], "f1_70": f1[0.7], "exact": fl["exercise"]["selective_score"],
            "family": fl["exercise_family"]["selective_score"], "reps": fl["reps"]["selective_score"],
            "label_acc": s_["segmentation"]["accuracy"]}


def _mean(xs: list[float | None]) -> float | None:
    xs = [x for x in xs if x is not None]
    return st.fmean(xs) if xs else None


def _point(reps: list[dict[str, dict[str, Any]]], sids: list[str]) -> dict[str, float | None]:
    per = [_pooled(r, sids) for r in reps]
    return {k: _mean([p[k] for p in per]) for k in per[0]}


def _ci(samples: list[float | None]) -> tuple[float, float] | None:
    xs = sorted(x for x in samples if x is not None)
    if len(xs) < 20:
        return None
    return xs[int(0.025 * len(xs))], xs[int(0.975 * len(xs)) - 1]


def compare(runs: dict[str, Path], pairs: list[tuple[str, str]], n_boot: int = 2000, seed: int = 0) -> str:
    truth = load_ground_truth(DEFAULT_GT)
    data = {k: _session_rows(v, truth) for k, v in runs.items()}
    sids = sorted(set.intersection(*[set.intersection(*[set(r) for r in reps]) for reps in data.values()]))
    rng = random.Random(seed)
    boots = [[rng.choice(sids) for _ in sids] for _ in range(n_boot)]
    pts = {k: _point(reps, sids) for k, reps in data.items()}
    bs = {k: [_point(reps, b) for b in boots] for k, reps in data.items()}

    def f(v: float | None, pct: bool = False) -> str:
        return "–" if v is None else (f"{100 * v:.1f}%" if pct else f"{v:+.2f}")

    out = [f"{len(sids)} sessions: {', '.join(sids)}; {n_boot} bootstrap resamples over sessions.", "",
           "| Run | Reps | Set F1 @0.5 (95% CI) | F1 @0.3 / @0.7 | Exact | Family | Reps score | Label acc | "
           "Tokens / window (turn 1, median) | $ / session | Median s / session | Closer looks / session | "
           "Start / end error, median s |", "|" + " --- |" * 13]
    for k, reps in data.items():
        p, ci = pts[k], _ci([b["f1_50"] for b in bs[k]])
        cells = [r[s] for r in reps for s in sids]
        toks = [t for c in cells for t in c["first_turn_tokens"]]
        errs = [e for c in cells for e in c["errs"]]
        ci_s = f" ({100 * ci[0]:.1f}–{100 * ci[1]:.1f})" if ci else ""
        tok_s = f"{st.median(toks):,.0f}" if toks else "–"
        err_s = f"{st.median(e[0] for e in errs):+.1f} / {st.median(e[1] for e in errs):+.1f}" if errs else "–"
        out.append(f"| {k} | {len(reps)} | {f(p['f1_50'], True)}{ci_s} | {f(p['f1_30'], True)} / {f(p['f1_70'], True)} | "
                   f"{f(p['exact'])} | {f(p['family'])} | {f(p['reps'])} | {f(p['label_acc'], True)} | {tok_s} | "
                   f"${st.fmean(c['usd'] for c in cells):.3f} | {st.median(c['wall'] for c in cells):.0f} | "
                   f"{st.fmean(c['looks'] for c in cells):.1f} | {err_s} |")
    if pairs:
        out += ["", "| Pair (a − b) | Δ Set F1 (95% CI) | Δ Exact (95% CI) | Δ Family | Δ Reps | Token ratio a / b | "
                "Sessions where a wins (F1) |", "|" + " --- |" * 7]
        for a, b in pairs:
            d = [(x["f1_50"] - y["f1_50"]) if None not in (x["f1_50"], y["f1_50"]) else None for x, y in zip(bs[a], bs[b])]
            dx = [(x["exact"] - y["exact"]) if None not in (x["exact"], y["exact"]) else None for x, y in zip(bs[a], bs[b])]
            ci, cix = _ci(d), _ci(dx)
            diff = {k: (pts[a][k] - pts[b][k]) if None not in (pts[a][k], pts[b][k]) else None for k in pts[a]}
            ta = [t for r in data[a] for s in sids for t in r[s]["first_turn_tokens"]]
            tb = [t for r in data[b] for s in sids for t in r[s]["first_turn_tokens"]]
            ratio = f"{st.median(ta) / st.median(tb):.2f}" if ta and tb else "–"
            wins = sum((_point(data[a], [s])["f1_50"] or 0) > (_point(data[b], [s])["f1_50"] or 0) for s in sids)
            out.append(f"| {a} − {b} | {100 * diff['f1_50']:+.1f} pts"
                       + (f" ({100 * ci[0]:+.1f} to {100 * ci[1]:+.1f})" if ci else "")
                       + f" | {f(diff['exact'])}" + (f" ({cix[0]:+.2f} to {cix[1]:+.2f})" if cix else "")
                       + f" | {f(diff['family'])} | {f(diff['reps'])} | {ratio} | {wins} / {len(sids)} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="label=run_dir")
    ap.add_argument("--pair", action="append", default=[], help="a:b, reported as a - b")
    ap.add_argument("--boot", type=int, default=2000)
    args = ap.parse_args(argv)
    runs = dict(r.split("=", 1) for r in args.runs)
    print(compare({k: Path(v) for k, v in runs.items()}, [tuple(p.split(":", 1)) for p in args.pair], args.boot))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
