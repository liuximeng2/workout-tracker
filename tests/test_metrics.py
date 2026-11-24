"""Unit tests for the building blocks of eval/metrics.py and workout_log."""

import json
from pathlib import Path

import pytest

from eval import metrics as M
from eval.score import DEFAULT_GT, load_ground_truth, score
from workout_log.convert import annotation_to_log
from workout_log.validate import validate_log, vocabulary

REPO = Path(__file__).resolve().parent.parent


# ---- outcomes ---------------------------------------------------------------------------------

@pytest.mark.parametrize("gt,pred,expected", [
    ("squat", "squat", "correct"),
    ("squat", "deadlift", "wrong"),
    (None, "squat", "wrong_unanswerable"),
    ("squat", None, "abstain_missed"),
    (None, None, "abstain_ok"),
    (45.0, M.INCOMPARABLE, "wrong"),
    (None, M.INCOMPARABLE, "wrong_unanswerable"),
])
def test_outcome(gt, pred, expected):
    assert M.outcome(gt, pred) == expected


def test_selective_score_normalizes_by_answerable_sets():
    t = M.FieldTally()
    for o in ["correct", "correct", "wrong", "abstain_missed", "abstain_ok", "wrong_unanswerable"]:
        t.add({"outcome": o})
    s = t.summary("exercise", wrong_penalty=1.0)
    assert s["answerable"] == 4          # correct x2, wrong, abstain_missed
    assert s["points"] == 0              # 2 - 1 - 1
    assert s["selective_score"] == 0
    assert s["coverage"] == pytest.approx(4 / 6)
    assert t.summary("exercise", wrong_penalty=0.5)["selective_score"] == pytest.approx(1 / 4)


# ---- weight -----------------------------------------------------------------------------------

def test_weight_value_per_side_rules():
    assert M.weight_value({"unit": "lb", "per_side": 45}, per_side=True) == 45
    assert M.weight_value({"unit": "lb", "value": 135, "bar": 45}, per_side=True) == 45
    assert M.weight_value({"unit": "lb", "value": 135}, per_side=True) is M.INCOMPARABLE
    assert M.weight_value({"unit": "lb", "value": 25}, per_side=False) == 25
    assert M.weight_value({"unit": "kg", "value": 25}, per_side=False) is M.INCOMPARABLE
    assert M.weight_value(None, per_side=True) is None


# ---- matching ---------------------------------------------------------------------------------

def _s(a, b):
    return {"start": a, "end": b}


def test_iou():
    assert M.iou(_s(0, 10), _s(0, 10)) == 1
    assert M.iou(_s(0, 10), _s(5, 15)) == pytest.approx(5 / 15)
    assert M.iou(_s(0, 10), _s(10, 20)) == 0


def test_matching_is_one_to_one_and_thresholded():
    gt = [_s(0, 10), _s(20, 30)]
    pred = [_s(1, 10), _s(0, 4), _s(22, 40)]
    pairs = M.match_sets(gt, pred)
    assert [(g, p) for g, p, _ in pairs] == [(0, 0)]  # (20,30)-(22,40) has IoU 8/20 < 0.5


def test_segmentation_confusion_counts_seconds():
    gt = [{"start": 0, "end": 10, "label": "rest"}, {"start": 10, "end": 20, "label": "exercising"}]
    pred = [{"start": 0, "end": 12, "label": "rest"}, {"start": 12, "end": 20, "label": "exercising"}]
    conf = M.segmentation_confusion(gt, pred, 20)
    assert conf["exercising"]["rest"] == pytest.approx(2)
    s = M.segmentation_summary(conf)
    assert s["accuracy"] == pytest.approx(0.9)


def test_binary_view_merges_setup_into_rest():
    gt = [{"start": 0, "end": 10, "label": "setup"}, {"start": 10, "end": 20, "label": "exercising"}]
    pred = [{"start": 0, "end": 10, "label": "rest"}, {"start": 10, "end": 20, "label": "exercising"}]
    conf = M.segmentation_confusion(gt, pred, 20)
    assert M.segmentation_summary(conf)["accuracy"] == pytest.approx(0.5)
    binary = M.segmentation_summary(M.collapse(conf, M.BINARY), M.BINARY_LABELS)
    assert binary["accuracy"] == pytest.approx(1.0)
    assert binary["per_label"]["exercising"]["f1"] == pytest.approx(1.0)


# ---- real data --------------------------------------------------------------------------------

def _annotations():
    for p in sorted((REPO / "data" / "annotations").glob("*.json")):
        doc = json.loads(p.read_text())
        if "repetitions" in doc:
            yield p.stem, doc


@pytest.mark.parametrize("sid,doc", list(_annotations()), ids=lambda x: x if isinstance(x, str) else "")
def test_ground_truth_logs_are_valid(sid, doc):
    log = annotation_to_log(doc)
    errors = [i for i in validate_log(log, doc["duration_seconds"]) if i.level == "error"]
    assert errors == [], errors


def test_ground_truth_scores_perfectly_against_itself():
    gt = load_ground_truth(DEFAULT_GT, include_incomplete=True)
    result = score(gt, {sid: log for sid, (log, _) in gt.items()})
    pooled = result["pooled"]
    assert pooled["segmentation"]["accuracy"] == pytest.approx(1.0)
    assert pooled["sets"]["f1"] == 1.0
    assert pooled["log_accuracy"] == 1.0
    for f in ("exercise", "weight", "reps"):
        assert pooled["fields"][f]["selective_score"] == 1.0


def test_exercise_families_use_known_names():
    doc = json.loads(M.FAMILIES_PATH.read_text())
    names = [n for ns in doc["families"].values() for n in ns]
    assert len(names) == len(set(names)), "an exercise is in two families"
    assert set(names) <= vocabulary()
