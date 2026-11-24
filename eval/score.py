"""Score predicted workout logs against the human ground truth.

    uv run python -m eval.score --pred runs/<run>/predictions [--gt data/annotations] [--out metrics.json]

--pred is a directory of <session_id>.json files (or one file). Ground truth can be annotator files or
§5.2 logs. By default every *complete* ground-truth session is scored; a session without a prediction
is scored as an empty prediction (everything missed). Rules: eval/metrics.py and docs/scoring.html.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from workout_log.convert import as_log, is_annotation
from workout_log.validate import validate_log

from . import metrics as M

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GT = REPO_ROOT / "data" / "annotations"


def load_ground_truth(gt_dir: Path, include_incomplete: bool = False) -> dict[str, tuple[dict, float]]:
    """session_id -> (workout log, duration in s)."""
    out = {}
    for path in sorted(gt_dir.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if "segments" not in doc:  # exercise_types.json etc.
            continue
        if is_annotation(doc) and doc.get("annotation_status") != "complete" and not include_incomplete:
            continue
        log = as_log(doc)
        duration = doc.get("duration_seconds") or log.get("summary", {}).get("total_duration_s") \
            or max(s["end"] for s in log["segments"])
        out[log["session_id"]] = (log, float(duration))
    return out


def load_predictions(pred: Path) -> dict[str, dict]:
    paths = [pred] if pred.is_file() else sorted(pred.glob("*.json"))
    out = {}
    for path in paths:
        log = json.loads(path.read_text(encoding="utf-8"))
        out[log.get("session_id") or path.stem] = log
    return out


def score(
    gt: dict[str, tuple[dict, float]],
    preds: dict[str, dict],
    sessions: list[str] | None = None,
    wrong_penalty: float = 1.0,
) -> dict[str, Any]:
    sessions = sessions or sorted(gt)
    pooled = M.Tally()
    per_session = {}
    for sid in sessions:
        gt_log, duration = gt[sid]
        pred = preds.get(sid)
        if pred is None:
            issues = [{"level": "error", "code": "missing_prediction", "message": "no prediction file"}]
            pred = {"session_id": sid, "segments": [], "sets": []}
        else:
            found = validate_log(pred, duration=duration)
            issues = [{"level": i.level, "code": i.code, "message": i.message} for i in found]
        tally, rows = M.score_session(gt_log, pred, duration)
        pooled.merge(tally)
        per_session[sid] = {
            "valid": not any(i["level"] == "error" for i in issues),
            "issues": issues,
            **tally.summary(wrong_penalty),
            "per_set": rows,
        }
    return {
        "config": {
            "wrong_penalty": wrong_penalty, "iou_threshold": M.IOU_THRESHOLD,
            "sample_step_s": M.SAMPLE_STEP_S, "weight_tolerance_lb": M.WEIGHT_TOL_LB,
            "weight_tolerance_rel": M.WEIGHT_TOL_REL,
        },
        "sessions": sessions,
        "pooled": pooled.summary(wrong_penalty),
        "per_session": per_session,
    }


def _f(x: float | None, pct: bool = True) -> str:
    if x is None:
        return "  -  "
    return f"{100 * x:5.1f}" if pct else f"{x:5.2f}"


def format_table(result: dict[str, Any]) -> str:
    head = (f"{'session':<22} {'valid':>5} {'lblAcc':>6} {'exF1':>6} {'setF1':>6} │ "
            f"{'exSel':>6} {'exCov':>6} {'exAcc':>6} │ {'wSel':>6} {'wCov':>6} {'wAcc':>6} │ "
            f"{'rSel':>6} {'rMAE':>6} │ {'logAcc':>6}")
    lines = [head, "─" * len(head)]

    def row(name: str, r: dict[str, Any], valid: str) -> str:
        seg, sets, fl = r["segmentation"], r["sets"], r["fields"]
        ex, w, rp = fl["exercise"], fl["weight"], fl["reps"]
        return (f"{name:<22} {valid:>5} {_f(seg['accuracy']):>6} {_f(seg['per_label']['exercising']['f1']):>6} {_f(sets['f1']):>6} │ "
                f"{_f(ex['selective_score'], False):>6} {_f(ex['coverage']):>6} {_f(ex['accuracy_answered']):>6} │ "
                f"{_f(w['selective_score'], False):>6} {_f(w['coverage']):>6} {_f(w['accuracy_answered']):>6} │ "
                f"{_f(rp['selective_score'], False):>6} {_f(rp['mae'], False):>6} │ {_f(r['log_accuracy']):>6}")

    for sid in result["sessions"]:
        r = result["per_session"][sid]
        lines.append(row(sid, r, "yes" if r["valid"] else "NO"))
    lines.append("─" * len(head))
    lines.append(row("POOLED", result["pooled"], ""))
    lines.append("lblAcc / exF1: exercising vs. not exercising (setup counts as rest). "
                 "Percentages except Sel (selective score, -1..1) and MAE (reps). "
                 f"Wrong-answer penalty = {result['config']['wrong_penalty']}.")
    bad = [(sid, i) for sid in result["sessions"] for i in result["per_session"][sid]["issues"]]
    for sid, i in bad[:20]:
        lines.append(f"  {sid}: [{i['level']}] {i['code']}: {i['message']}")
    if len(bad) > 20:
        lines.append(f"  ... {len(bad) - 20} more issues in the JSON output")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pred", type=Path, required=True, help="directory of <session_id>.json, or one file")
    ap.add_argument("--gt", type=Path, default=DEFAULT_GT, help="ground-truth directory (default: data/annotations)")
    ap.add_argument("--sessions", help="comma-separated session ids (default: all complete ground truth)")
    ap.add_argument("--include-incomplete", action="store_true", help="also score annotations not marked complete")
    ap.add_argument("--wrong-penalty", type=float, default=1.0, help="score of a wrong answer is -penalty")
    ap.add_argument("--out", type=Path, help="write the full metrics JSON here")
    args = ap.parse_args(argv)

    gt = load_ground_truth(args.gt, args.include_incomplete)
    preds = load_predictions(args.pred)
    sessions = args.sessions.split(",") if args.sessions else None
    if args.pred.is_file() and not sessions:
        sessions = [sid for sid in preds if sid in gt]
    unknown = [s for s in (sessions or []) if s not in gt]
    if unknown:
        print(f"no (complete) ground truth for: {', '.join(unknown)}", file=sys.stderr)
        return 2

    result = score(gt, preds, sessions, args.wrong_penalty)
    print(format_table(result))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
