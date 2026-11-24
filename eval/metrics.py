"""Scoring a predicted workout log against the ground truth (PROJECT.md §6.2, simple first version).

Every rule here is explained, with worked examples, in docs/scoring.html.

1. Segmentation  - sample both timelines every ~0.1 s. Headline: exercising vs. not exercising (setup counts
                   as rest), label accuracy, per-label P/R/F1, macro-F1. The three-label view (exercising /
                   setup / rest) is kept as a diagnostic in `segmentation_3label`.
2. Set detection - one-to-one matching of exercising sets by temporal IoU >= 0.5; precision / recall / F1.
3. Set fields    - on matched sets, exercise / weight / reps each get an outcome:
                     correct (+1), wrong (-penalty), wrong_unanswerable (-penalty: ground truth is null,
                     the agent answered anyway), abstain_ok (0: both null), abstain_missed (0: agent
                     abstained, ground truth has a value).
                   selective score = points / number of matched sets whose ground truth has a value,
                   so a perfect log scores 1 and always abstaining scores 0.
4. Log accuracy  - fraction of ground-truth sets that were matched and whose three fields are all right
                   (correct, or both null). Missed sets count as wrong.
"""

from __future__ import annotations

import bisect
import json
import math
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Callable

LABELS = ("exercising", "setup", "rest")
# Headline segmentation is binary: setup is merged into rest. Setup boundaries are annotated unevenly
# (only when equipment handling is visible) and its usefulness, reading the weight, is scored by the weight field.
BINARY = {"exercising": "exercising", "setup": "not_exercising", "rest": "not_exercising"}
BINARY_LABELS = ("exercising", "not_exercising")
NO_LABEL = "none"  # prediction doesn't cover this moment (only for invalid predictions)
SAMPLE_STEP_S = 0.1
IOU_THRESHOLD = 0.5
WEIGHT_EPS_LB = 0.01  # "exact" weight match allows for float noise only
WEIGHT_TOL_LB = 5.0
WEIGHT_TOL_REL = 0.10

FAMILIES_PATH = Path(__file__).resolve().parent / "exercise_families.json"

OUTCOMES = ("correct", "wrong", "wrong_unanswerable", "abstain_ok", "abstain_missed")
FIELDS = ("exercise", "exercise_family", "weight", "reps")


# ---- segmentation -----------------------------------------------------------------------------


def _label_lookup(segments: list[dict[str, Any]]) -> Callable[[float], str]:
    segs = sorted(segments, key=lambda s: s["start"])
    starts = [s["start"] for s in segs]

    def at(t: float) -> str:
        i = bisect.bisect_right(starts, t) - 1
        if i < 0 or t >= segs[i]["end"]:
            return NO_LABEL
        return segs[i]["label"]

    return at


def segmentation_confusion(
    gt_segments: list[dict[str, Any]], pred_segments: list[dict[str, Any]], duration: float,
) -> dict[str, dict[str, float]]:
    """Seconds of ground-truth label (rows) x predicted label (columns)."""
    n = max(1, round(duration / SAMPLE_STEP_S))
    step = duration / n
    gt_at, pred_at = _label_lookup(gt_segments), _label_lookup(pred_segments)
    conf = {g: {p: 0.0 for p in (*LABELS, NO_LABEL)} for g in (*LABELS, NO_LABEL)}
    for i in range(n):
        t = (i + 0.5) * step  # sample at the middle of each step
        conf[gt_at(t)][pred_at(t)] += step
    return conf


def collapse(conf: dict[str, dict[str, float]], mapping: dict[str, str]) -> dict[str, dict[str, float]]:
    """Merge labels of a confusion matrix (e.g. setup -> not_exercising). Unmapped labels (none) stay."""
    out: dict[str, dict[str, float]] = {}
    for g, row in conf.items():
        for p, v in row.items():
            gg, pp = mapping.get(g, g), mapping.get(p, p)
            out.setdefault(gg, {})
            out[gg][pp] = out[gg].get(pp, 0.0) + v
    return out


def segmentation_summary(
    conf: dict[str, dict[str, float]], labels: tuple[str, ...] = LABELS,
) -> dict[str, Any]:
    total = sum(sum(row.values()) for row in conf.values())
    correct = sum(conf.get(l, {}).get(l, 0.0) for l in labels)
    per_label = {}
    f1s = []
    for l in labels:
        gt_s = sum(conf.get(l, {}).values())
        pred_s = sum(row.get(l, 0.0) for row in conf.values())
        tp = conf.get(l, {}).get(l, 0.0)
        precision = tp / pred_s if pred_s else None
        recall = tp / gt_s if gt_s else None
        f1 = 2 * tp / (gt_s + pred_s) if (gt_s + pred_s) else None
        per_label[l] = {"gt_s": gt_s, "pred_s": pred_s, "precision": precision, "recall": recall, "f1": f1}
        if f1 is not None:  # a label absent from both timelines doesn't count towards macro-F1
            f1s.append(f1)
    return {
        "seconds": total,
        "accuracy": correct / total if total else None,
        "macro_f1": sum(f1s) / len(f1s) if f1s else None,
        "per_label": per_label,
        "confusion_s": conf,
    }


# ---- set matching -----------------------------------------------------------------------------


def iou(a: dict[str, Any], b: dict[str, Any]) -> float:
    inter = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    union = (a["end"] - a["start"]) + (b["end"] - b["start"]) - inter
    return inter / union if union > 0 else 0.0


def match_sets(
    gt_sets: list[dict[str, Any]], pred_sets: list[dict[str, Any]], threshold: float = IOU_THRESHOLD,
) -> list[tuple[int, int, float]]:
    """One-to-one (gt index, pred index, IoU) pairs with IoU >= threshold, highest IoU first.

    Sets don't overlap within a log, so a set can have IoU > 0.5 with at most one set of the other log;
    greedy matching is therefore exact (no Hungarian algorithm needed).
    """
    candidates = sorted(
        ((iou(g, p), gi, pi) for gi, g in enumerate(gt_sets) for pi, p in enumerate(pred_sets)),
        key=lambda c: (-c[0], c[1], c[2]),
    )
    used_g, used_p, pairs = set(), set(), []
    for v, gi, pi in candidates:
        if v < threshold:
            break
        if gi in used_g or pi in used_p:
            continue
        used_g.add(gi)
        used_p.add(pi)
        pairs.append((gi, pi, v))
    return sorted(pairs)


# ---- per-field outcomes -----------------------------------------------------------------------


class _Incomparable:
    """An answer that can't be compared (e.g. barbell weight without per_side). Counts as wrong."""

    def __repr__(self) -> str:
        return "INCOMPARABLE"


INCOMPARABLE = _Incomparable()


def outcome(gt: Any, pred: Any, equal: Callable[[Any, Any], bool] = lambda a, b: a == b) -> str:
    if pred is None:
        return "abstain_ok" if gt is None else "abstain_missed"
    if gt is None:
        return "wrong_unanswerable"
    if pred is INCOMPARABLE:
        return "wrong"
    return "correct" if equal(gt, pred) else "wrong"


def is_right(o: str) -> bool:
    """For log accuracy: the field matches the ground truth (including 'both can't tell')."""
    return o in ("correct", "abstain_ok")


@cache
def _families() -> dict[str, str]:
    doc = json.loads(FAMILIES_PATH.read_text(encoding="utf-8"))
    return {name: fam for fam, names in doc["families"].items() for name in names}


def family(name: str | None) -> str | None:
    return None if name is None else _families().get(name, name)


def weight_value(weight: dict[str, Any] | None, per_side: bool) -> Any:
    """The number that is compared: plates per side when the ground truth has per_side, else the value."""
    if weight is None:
        return None
    if weight.get("unit", "lb") != "lb":
        return INCOMPARABLE
    if per_side:
        if weight.get("per_side") is not None:
            return float(weight["per_side"])
        if weight.get("value") is not None and weight.get("bar") is not None:
            return (float(weight["value"]) - float(weight["bar"])) / 2
        return INCOMPARABLE
    if weight.get("value") is not None:
        return float(weight["value"])
    return INCOMPARABLE


def _weight_equal(a: float, b: float) -> bool:
    return abs(a - b) <= WEIGHT_EPS_LB


def compare_set(gt: dict[str, Any], pred: dict[str, Any]) -> dict[str, Any]:
    gw = gt.get("weight")
    per_side = gw is not None and gw.get("per_side") is not None
    g_w, p_w = weight_value(gw, per_side), weight_value(pred.get("weight"), per_side)
    row = {
        "exercise": {"gt": gt["exercise"], "pred": pred["exercise"],
                     "outcome": outcome(gt["exercise"], pred["exercise"])},
        "exercise_family": {"gt": family(gt["exercise"]), "pred": family(pred["exercise"]),
                            "outcome": outcome(family(gt["exercise"]), family(pred["exercise"]))},
        "weight": {"gt": g_w, "pred": "not comparable" if p_w is INCOMPARABLE else p_w,
                   "compared": "per_side" if per_side else "value",
                   "outcome": outcome(g_w, p_w, _weight_equal)},
        "reps": {"gt": gt["reps"], "pred": pred["reps"], "outcome": outcome(gt["reps"], pred["reps"])},
    }
    if p_w is INCOMPARABLE:
        row["weight"]["note"] = "answer can't be compared (missing per_side / value, or not lb)"
    row["log_correct"] = all(is_right(row[f]["outcome"]) for f in ("exercise", "weight", "reps"))
    return row


# ---- tallies (summable across sessions) -------------------------------------------------------


@dataclass
class FieldTally:
    counts: dict[str, int] = field(default_factory=lambda: {o: 0 for o in OUTCOMES})
    abs_errors: list[float] = field(default_factory=list)  # gt and pred both numeric (weight, reps)
    rel_errors: list[float] = field(default_factory=list)  # weight only

    def add(self, cell: dict[str, Any]) -> None:
        self.counts[cell["outcome"]] += 1
        g, p = cell.get("gt"), cell.get("pred")
        if isinstance(g, (int, float)) and isinstance(p, (int, float)) and not isinstance(g, bool):
            self.abs_errors.append(abs(p - g))
            self.rel_errors.append(abs(p - g) / g if g else (0.0 if p == g else math.inf))

    def merge(self, other: FieldTally) -> None:
        for o in OUTCOMES:
            self.counts[o] += other.counts[o]
        self.abs_errors += other.abs_errors
        self.rel_errors += other.rel_errors

    def summary(self, name: str, wrong_penalty: float) -> dict[str, Any]:
        c = self.counts
        n = sum(c.values())
        wrong = c["wrong"] + c["wrong_unanswerable"]
        answered = c["correct"] + wrong
        # Sets where the ground truth has a value: the most points an agent can earn. Normalizing by this
        # (not by n) makes a perfect agent score 1 however many sets are unanswerable; always abstaining is 0.
        answerable = c["correct"] + c["wrong"] + c["abstain_missed"]
        points = c["correct"] - wrong_penalty * wrong
        out: dict[str, Any] = {
            "n": n,
            **c,
            "answered": answered,
            "answerable": answerable,
            "points": points,
            "selective_score": points / answerable if answerable else None,
            "coverage": answered / n if n else None,
            "accuracy_answered": c["correct"] / answered if answered else None,
            "right": (c["correct"] + c["abstain_ok"]) / n if n else None,
        }
        errs = self.abs_errors
        if name == "reps":
            out["mae"] = sum(errs) / len(errs) if errs else None
            out["within_1"] = sum(e <= 1 for e in errs) / len(errs) if errs else None
            out["n_compared"] = len(errs)
        if name == "weight":
            out["within_5lb"] = sum(e <= WEIGHT_TOL_LB for e in errs) / len(errs) if errs else None
            out["within_10pct"] = (
                sum(r <= WEIGHT_TOL_REL + 1e-9 for r in self.rel_errors) / len(errs) if errs else None
            )
            out["n_compared"] = len(errs)
        return out


@dataclass
class Tally:
    """Everything needed to compute the metrics; tallies of several sessions can be merged (pooled)."""

    confusion: dict[str, dict[str, float]] = field(
        default_factory=lambda: {g: {p: 0.0 for p in (*LABELS, NO_LABEL)} for g in (*LABELS, NO_LABEL)})
    n_gt_sets: int = 0
    n_pred_sets: int = 0
    n_matched: int = 0
    iou_sum: float = 0.0
    n_log_correct: int = 0
    fields: dict[str, FieldTally] = field(default_factory=lambda: {f: FieldTally() for f in FIELDS})

    def merge(self, o: Tally) -> None:
        for g in self.confusion:
            for p in self.confusion[g]:
                self.confusion[g][p] += o.confusion[g][p]
        self.n_gt_sets += o.n_gt_sets
        self.n_pred_sets += o.n_pred_sets
        self.n_matched += o.n_matched
        self.iou_sum += o.iou_sum
        self.n_log_correct += o.n_log_correct
        for f in FIELDS:
            self.fields[f].merge(o.fields[f])

    def summary(self, wrong_penalty: float = 1.0) -> dict[str, Any]:
        p = self.n_matched / self.n_pred_sets if self.n_pred_sets else None
        r = self.n_matched / self.n_gt_sets if self.n_gt_sets else None
        f1 = 2 * self.n_matched / (self.n_gt_sets + self.n_pred_sets) if (self.n_gt_sets + self.n_pred_sets) else None
        return {
            "segmentation": segmentation_summary(collapse(self.confusion, BINARY), BINARY_LABELS),
            "segmentation_3label": segmentation_summary(self.confusion),
            "sets": {
                "n_gt": self.n_gt_sets, "n_pred": self.n_pred_sets, "n_matched": self.n_matched,
                "precision": p, "recall": r, "f1": f1,
                "mean_iou_matched": self.iou_sum / self.n_matched if self.n_matched else None,
            },
            "fields": {f: self.fields[f].summary(f, wrong_penalty) for f in FIELDS},
            "log_accuracy": self.n_log_correct / self.n_gt_sets if self.n_gt_sets else None,
            "n_log_correct": self.n_log_correct,
        }


def score_session(gt_log: dict[str, Any], pred_log: dict[str, Any], duration: float) -> tuple[Tally, list[dict]]:
    """Tally one session. Returns the tally and one row per set (matched, missed or extra)."""
    t = Tally()
    t.confusion = segmentation_confusion(gt_log["segments"], pred_log.get("segments", []), duration)

    gt_sets = sorted(gt_log["sets"], key=lambda s: s["start"])
    pred_sets = sorted(pred_log.get("sets", []), key=lambda s: s["start"])
    pairs = match_sets(gt_sets, pred_sets)
    t.n_gt_sets, t.n_pred_sets, t.n_matched = len(gt_sets), len(pred_sets), len(pairs)

    rows: list[dict[str, Any]] = []
    by_gt = {gi: (pi, v) for gi, pi, v in pairs}
    matched_pred = {pi for _, pi, _ in pairs}
    for gi, g in enumerate(gt_sets):
        base = {"gt_set_id": g["set_id"], "gt_start": g["start"], "gt_end": g["end"]}
        if gi not in by_gt:
            rows.append({**base, "status": "missed", "log_correct": False})
            continue
        pi, v = by_gt[gi]
        p = pred_sets[pi]
        cmp = compare_set(g, p)
        t.iou_sum += v
        t.n_log_correct += cmp["log_correct"]
        for f in FIELDS:
            t.fields[f].add(cmp[f])
        rows.append({**base, "status": "matched", "pred_set_id": p["set_id"], "pred_start": p["start"],
                     "pred_end": p["end"], "iou": v, **cmp})
    for pi, p in enumerate(pred_sets):
        if pi not in matched_pred:
            rows.append({"status": "extra", "pred_set_id": p["set_id"], "pred_start": p["start"],
                         "pred_end": p["end"]})
    return t, rows
