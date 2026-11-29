"""Patch a run with re-runs of some of its sessions (e.g. episodes a provider outage cut short), and re-score.

    uv run python -m eval.merge runs/<base> runs/<patch> [runs/<patch2> ...]

Writes runs/<base>_merged: for each rep<k>, every session's prediction, trace and efficiency come from the
last patch run that has that session in its rep<k>, else from the base run. Sessions only in a patch run are
added. Accuracy and pooled efficiency
are recomputed, as eval.run does. The config records which sessions came from where.
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
from pathlib import Path

import yaml

from . import efficiency as E
from .run import headline
from .score import DEFAULT_GT, load_ground_truth, score


def merge(base: Path, patches: list[Path]) -> Path:
    truth = load_ground_truth(DEFAULT_GT)
    cfg = yaml.safe_load((base / "config.yaml").read_text())
    sessions = list(cfg["sessions"])
    for run in patches:  # sessions only in a patch run are added (e.g. new clips run separately)
        sessions += [s for s in yaml.safe_load((run / "config.yaml").read_text())["sessions"] if s not in sessions]
    out = base.with_name(base.name + "_merged")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir()
    reps, sources = [], {}
    for rep in sorted(p.name for p in base.glob("rep*") if (p / "metrics.json").exists()):
        per, src = {}, {}
        for run in [base, *patches]:
            d = run / rep
            if not (d / "metrics.json").exists():
                continue
            eff = json.loads((d / "metrics.json").read_text())["efficiency"]["per_session"]
            for s in sessions:
                if s in eff:
                    per[s], src[s] = eff[s], run
        o = out / rep
        for sub in ("predictions", "traces"):
            (o / sub).mkdir(parents=True)
        for s in sessions:
            shutil.copy(src[s] / rep / "predictions" / f"{s}.json", o / "predictions" / f"{s}.json")
            if (src[s] / rep / "traces" / f"{s}.jsonl").exists():
                shutil.copy(src[s] / rep / "traces" / f"{s}.jsonl", o / "traces" / f"{s}.jsonl")
        preds = {s: json.loads((o / "predictions" / f"{s}.json").read_text()) for s in sessions}
        acc = score(truth, preds, sessions)
        eff = {"per_session": per, "pooled": E.pool(per)}
        (o / "metrics.json").write_text(json.dumps({"accuracy": acc, "efficiency": eff}, indent=2, default=str))
        reps.append(headline(acc["pooled"], eff["pooled"]))
        sources[rep] = {s: src[s].name for s in sessions if src[s] != base}
    agg = {}
    for k in reps[0]:
        vals = [x[k] for x in reps if isinstance(x[k], (int, float))]
        agg[k] = {"mean": statistics.fmean(vals), "min": min(vals), "max": max(vals)} if vals else None
    meta = {**cfg, "sessions": sessions, "merged_from": {"base": base.name, "patched_sessions": sources}}
    (out / "config.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
    (out / "metrics.json").write_text(json.dumps({"config": meta, "repeats": reps, "aggregate": agg}, indent=2,
                                                 default=str))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", type=Path)
    ap.add_argument("patches", type=Path, nargs="+")
    a = ap.parse_args(argv)
    print(f"wrote {merge(a.base, a.patches)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
