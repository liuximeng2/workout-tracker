"""Small hand-built scoring scenarios: "what happens to the score if ...".

Used twice: tests/test_scoring_examples.py checks the expected numbers, and docs/build_scoring_doc.py
draws each one in docs/scoring.html with the numbers the scorer actually produces.

Every scenario uses the same 120 s ground truth:

    0-20 rest | 20-30 setup | 30-60 SET s1 | 60-80 rest | 80-100 SET s2 | 100-120 rest

    s1: barbell_bench_press, 135 lb total on a 45 lb bar = 45 lb per side, 10 reps
    s2: lat_pulldown, weight not visible (null), 12 reps
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

DURATION = 120.0


def _seg(start: float, end: float, label: str, set_id: str | None = None) -> dict[str, Any]:
    return {"start": start, "end": end, "label": label, **({"set_id": set_id} if set_id else {})}


def _set(set_id: str, start: float, end: float, exercise: str | None, weight: dict | None, reps: int | None,
         equipment: str | None = None) -> dict[str, Any]:
    return {"set_id": set_id, "exercise": exercise, "equipment": equipment, "weight": weight, "reps": reps,
            "start": start, "end": end}


def ground_truth() -> dict[str, Any]:
    return {
        "session_id": "example",
        "segments": [
            _seg(0, 20, "rest"), _seg(20, 30, "setup"), _seg(30, 60, "exercising", "s1"),
            _seg(60, 80, "rest"), _seg(80, 100, "exercising", "s2"), _seg(100, 120, "rest"),
        ],
        "sets": [
            _set("s1", 30, 60, "barbell_bench_press", {"value": 135, "unit": "lb", "bar": 45, "per_side": 45}, 10,
                 "barbell"),
            _set("s2", 80, 100, "lat_pulldown", None, 12, "cable"),
        ],
    }


def _pred(**changes: Any) -> dict[str, Any]:
    """The perfect prediction with s1 / s2 fields replaced: _pred(s1={"reps": 9})."""
    log = copy.deepcopy(ground_truth())
    for s in log["sets"]:
        s.update(changes.get(s["set_id"], {}))
    return log


def _timeline(segments: list[dict], sets: list[dict]) -> dict[str, Any]:
    return {"session_id": "example", "segments": segments, "sets": sets}


S1 = ground_truth()["sets"][0]
S2 = ground_truth()["sets"][1]


def _moved(s: dict, start: float, end: float, set_id: str | None = None) -> dict:
    return {**copy.deepcopy(s), "start": start, "end": end, **({"set_id": set_id} if set_id else {})}


@dataclass
class Example:
    id: str
    group: str
    title: str          # "What if ..."
    explanation: str    # what happens and why (HTML allowed)
    pred: dict[str, Any]
    expect: dict[str, Any] = field(default_factory=dict)  # dotted metric path -> value (checked by tests)


EXAMPLES: list[Example] = [
    # ---- timeline and set detection ---------------------------------------------------------
    Example(
        "perfect", "Timeline & set detection",
        "the prediction is identical to the ground truth?",
        "Everything is 1 / 100 %. Note that the weight of s2 is <code>null</code> in both: that is a "
        "<b>correct abstention</b>. It earns 0 points but doesn't lower the selective score, because the "
        "score is divided by the number of sets whose answer is visible (here 1).",
        _pred(),
        {"segmentation.accuracy": 1.0, "sets.f1": 1.0, "fields.exercise.selective_score": 1.0,
         "fields.weight.selective_score": 1.0, "fields.weight.abstain_ok": 1, "log_accuracy": 1.0},
    ),
    Example(
        "shift_2s", "Timeline & set detection",
        "the agent starts and ends set s1 two seconds late?",
        "Only the 4 seconds that disagree are lost from label accuracy (2 s at each end). The set still "
        "matches (IoU = 28 / 32 = 0.875 ≥ 0.5), so exercise, weight and reps are scored as usual and the "
        "log is still 100 % right. <b>Small boundary errors cost a little label accuracy and nothing else.</b>",
        _timeline(
            [_seg(0, 20, "rest"), _seg(20, 32, "setup"), _seg(32, 62, "exercising", "s1"), _seg(62, 80, "rest"),
             _seg(80, 100, "exercising", "s2"), _seg(100, 120, "rest")],
            [_moved(S1, 32, 62), copy.deepcopy(S2)]),
        {"segmentation.accuracy": 116 / 120, "sets.n_matched": 2, "log_accuracy": 1.0},
    ),
    Example(
        "shift_far", "Timeline & set detection",
        "the agent's set s1 is shifted by 15 s?",
        "IoU = 15 / 45 = 0.33 &lt; 0.5, so the prediction <b>doesn't match</b> s1: s1 counts as "
        "<b>missed</b> and the predicted set as an <b>extra</b>. Its exercise, weight and reps are not "
        "scored at all, even though they're right, and s1 is wrong in the log accuracy.",
        _timeline(
            [_seg(0, 20, "rest"), _seg(20, 45, "setup"), _seg(45, 75, "exercising", "s1"), _seg(75, 80, "rest"),
             _seg(80, 100, "exercising", "s2"), _seg(100, 120, "rest")],
            [_moved(S1, 45, 75), copy.deepcopy(S2)]),
        {"sets.n_matched": 1, "sets.precision": 0.5, "sets.recall": 0.5, "log_accuracy": 0.5},
    ),
    Example(
        "missed_set", "Timeline & set detection",
        "the agent misses set s2 completely (calls it rest)?",
        "Recall drops to 1 / 2; precision stays 1. Field scores only cover matched sets, so they still "
        "look perfect. That's why <b>log accuracy divides by the true sets</b>: it drops to 50 %, which is "
        "the number that shows the miss.",
        _timeline(
            [_seg(0, 20, "rest"), _seg(20, 30, "setup"), _seg(30, 60, "exercising", "s1"), _seg(60, 120, "rest")],
            [copy.deepcopy(S1)]),
        {"sets.recall": 0.5, "sets.precision": 1.0, "fields.exercise.selective_score": 1.0,
         "log_accuracy": 0.5, "segmentation.accuracy": 100 / 120},
    ),
    Example(
        "extra_set", "Timeline & set detection",
        "the agent invents a set during the last rest?",
        "Precision drops to 2 / 3. The invented set has no partner, so its fields aren't scored, and log "
        "accuracy (which counts true sets) is unchanged. The cost of an invented set shows up in "
        "<b>precision</b> and label accuracy only.",
        _timeline(
            [_seg(0, 20, "rest"), _seg(20, 30, "setup"), _seg(30, 60, "exercising", "s1"), _seg(60, 80, "rest"),
             _seg(80, 100, "exercising", "s2"), _seg(100, 105, "rest"), _seg(105, 115, "exercising", "x1"),
             _seg(115, 120, "rest")],
            [copy.deepcopy(S1), copy.deepcopy(S2), _set("x1", 105, 115, "barbell_bench_press", None, 8)]),
        {"sets.precision": 2 / 3, "sets.recall": 1.0, "log_accuracy": 1.0},
    ),
    Example(
        "merged", "Timeline & set detection",
        "the agent merges both sets into one long set (30-100 s)?",
        "The long set overlaps s1 with IoU = 30 / 70 = 0.43 and s2 with 20 / 70 = 0.29, both below 0.5. "
        "<b>Nothing matches</b>: two missed sets and one extra, log accuracy 0, although 50 of 70 "
        "seconds really were exercising.",
        _timeline(
            [_seg(0, 20, "rest"), _seg(20, 30, "setup"), _seg(30, 100, "exercising", "m1"), _seg(100, 120, "rest")],
            [_moved(S1, 30, 100, "m1")]),
        {"sets.n_matched": 0, "sets.f1": 0.0, "log_accuracy": 0.0, "segmentation.accuracy": 100 / 120},
    ),
    Example(
        "split", "Timeline & set detection",
        "the agent splits set s1 into two halves (30-46 s and 46-60 s)?",
        "Each half is compared with s1: IoU 16 / 30 = 0.53 and 14 / 30 = 0.47. Only the larger half "
        "matches. The other is an extra set. Matching is <b>one-to-one</b>: a true set can never be "
        "matched twice. The matched half reports its own reps (here 5 instead of 10), so reps are wrong too.",
        _timeline(
            [_seg(0, 20, "rest"), _seg(20, 30, "setup"), _seg(30, 46, "exercising", "a"),
             _seg(46, 60, "exercising", "b"), _seg(60, 80, "rest"), _seg(80, 100, "exercising", "s2"),
             _seg(100, 120, "rest")],
            [{**_moved(S1, 30, 46, "a"), "reps": 5}, {**_moved(S1, 46, 60, "b"), "reps": 5}, copy.deepcopy(S2)]),
        {"sets.n_matched": 2, "sets.n_pred": 3, "fields.reps.wrong": 1, "log_accuracy": 0.5},
    ),
    Example(
        "no_setup", "Timeline & set detection",
        "the agent never predicts setup (calls the 20-30 s setup rest)?",
        "<b>No effect on the headline.</b> The headline timeline metric is exercising vs. not exercising, "
        "so setup and rest are the same label there: label accuracy stays 100 %. The three-label diagnostic "
        "(<code>segmentation_3label</code>) does see it: 110 / 120 seconds right, and setup F1 = 0, which drags "
        "its macro-F1 down to 0.64. Setup still matters indirectly: it's where the weight is readable, and "
        "the weight score rewards reading it.",
        _timeline(
            [_seg(0, 30, "rest"), _seg(30, 60, "exercising", "s1"), _seg(60, 80, "rest"),
             _seg(80, 100, "exercising", "s2"), _seg(100, 120, "rest")],
            [copy.deepcopy(S1), copy.deepcopy(S2)]),
        {"segmentation.accuracy": 1.0, "segmentation_3label.accuracy": 110 / 120,
         "segmentation_3label.per_label.setup.f1": 0.0,
         "segmentation_3label.macro_f1": (1 + 0 + 120 / 130) / 3, "log_accuracy": 1.0},
    ),
    Example(
        "gap", "Timeline & set detection",
        "the agent's timeline has a hole (nothing predicted for 60-80 s)?",
        "The prediction is <b>invalid</b> (the validator reports a <code>gap</code> error and the score "
        "table shows valid = NO), but it is still scored: the 20 uncovered seconds count as wrong labels. "
        "A broken run shows up as a low score, not a crash.",
        _timeline(
            [_seg(0, 20, "rest"), _seg(20, 30, "setup"), _seg(30, 60, "exercising", "s1"),
             _seg(80, 100, "exercising", "s2"), _seg(100, 120, "rest")],
            [copy.deepcopy(S1), copy.deepcopy(S2)]),
        {"segmentation.accuracy": 100 / 120, "valid": False, "log_accuracy": 1.0},
    ),

    # ---- exercise -------------------------------------------------------------------------------
    Example(
        "exercise_variant", "Exercise",
        "the agent says incline bench press instead of (flat) barbell bench press?",
        "Exact match fails: exercise −1. The lenient <b>family</b> metric counts it as right, because both "
        "are in the <code>bench_press</code> family (<code>eval/exercise_families.json</code>). The log entry "
        "for s1 is wrong (log accuracy uses exact names).",
        _pred(s1={"exercise": "incline_barbell_bench_press"}),
        {"fields.exercise.wrong": 1, "fields.exercise.selective_score": 0.0,
         "fields.exercise_family.correct": 2, "log_accuracy": 0.5},
    ),
    Example(
        "exercise_abstain", "Exercise",
        "the agent says it can't tell the exercise of s1 (exercise: null)?",
        "Abstaining scores 0 (not −1), but s1's exercise <i>was</i> visible, so it is a <b>missed "
        "opportunity</b> (<code>abstain_missed</code>): coverage drops to 50 % and the selective score "
        "to (1 + 0) / 2 = 0.5. Better than a wrong guess (0.0), worse than the right answer (1.0).",
        _pred(s1={"exercise": None}),
        {"fields.exercise.abstain_missed": 1, "fields.exercise.selective_score": 0.5,
         "fields.exercise.coverage": 0.5, "log_accuracy": 0.5},
    ),

    # ---- weight ---------------------------------------------------------------------------------
    Example(
        "weight_wrong_bar", "Weight",
        "the agent assumes a 25 lb bar (115 lb total) but sees 45 lb plates on each side?",
        "Barbell sets are compared on <b>plates per side</b>, since the bar's weight usually isn't visible. "
        "The agent's per side (45) equals the truth (45), so the weight is <b>correct</b> even though the "
        "total differs. An agent only needs to output <code>per_side</code> for bar-loaded sets.",
        _pred(s1={"weight": {"value": 115, "unit": "lb", "bar": 25, "per_side": 45}}),
        {"fields.weight.correct": 1, "fields.weight.selective_score": 1.0, "log_accuracy": 1.0},
    ),
    Example(
        "weight_close", "Weight",
        "the agent's weight is 5 lb per side too heavy (50 instead of 45)?",
        "The selective score needs an <b>exact</b> match, so this is wrong: −1. The secondary "
        "diagnostics on answered sets show it was close: within ±5 lb = 100 %, within ±10 % = no "
        "(5 / 45 = 11 %). The tolerances apply to the compared number, i.e. per side for barbells.",
        _pred(s1={"weight": {"unit": "lb", "per_side": 50}}),
        {"fields.weight.wrong": 1, "fields.weight.selective_score": -1.0, "fields.weight.within_5lb": 1.0,
         "fields.weight.within_10pct": 0.0},
    ),
    Example(
        "weight_total_only", "Weight",
        "the agent gives only a barbell total (135 lb) with no bar and no per_side?",
        "Plates per side can't be worked out from a total without the bar weight, so the answer is "
        "<b>incomparable</b> and counts as wrong (−1). The validator warns about this "
        "(<code>bar_loaded_without_per_side</code>).",
        _pred(s1={"weight": {"value": 135, "unit": "lb"}}),
        {"fields.weight.wrong": 1, "fields.weight.selective_score": -1.0},
    ),
    Example(
        "weight_guess_unanswerable", "Weight",
        "the ground truth says s2's weight isn't visible (null), but the agent guesses 100 lb?",
        "This is <code>wrong_unanswerable</code>: −1, even if 100 lb happens to be the real weight. "
        "Null ground truth means <i>the video doesn't show it</i>, so the right answer is to abstain. "
        "With s1 correct the selective score is (1 − 1) / 1 = 0: the guess cancels the correct answer.",
        _pred(s2={"weight": {"value": 100, "unit": "lb"}}),
        {"fields.weight.wrong_unanswerable": 1, "fields.weight.selective_score": 0.0, "log_accuracy": 0.5},
    ),

    # ---- reps -----------------------------------------------------------------------------------
    Example(
        "reps_off_by_one", "Reps",
        "the agent counts 9 reps instead of 10 on s1?",
        "Rep count is exact-match for the selective score and the log, so this is wrong (−1). The "
        "secondary numbers show how close it was: reps MAE = 0.5 over the 2 compared sets, and "
        "within ±1 = 100 %.",
        _pred(s1={"reps": 9}),
        {"fields.reps.wrong": 1, "fields.reps.mae": 0.5, "fields.reps.within_1": 1.0, "log_accuracy": 0.5},
    ),
    Example(
        "reps_abstain", "Reps",
        "the agent says it can't count the reps of s2 (reps: null)?",
        "0 points (<code>abstain_missed</code>); s2's reps are known, so coverage is 50 % and the selective "
        "score is (1 + 0) / 2 = 0.5. MAE is computed only where both sides gave a number.",
        _pred(s2={"reps": None}),
        {"fields.reps.abstain_missed": 1, "fields.reps.selective_score": 0.5, "fields.reps.mae": 0.0},
    ),

    # ---- whole-log strategies -------------------------------------------------------------------
    Example(
        "always_abstain", "Strategies",
        "the agent finds the sets perfectly but abstains on every field?",
        "All selective scores are 0, and log accuracy is 0 because both sets had at least one visible "
        "field. This is the floor that any useful agent must beat: <b>guessing only pays if it's right "
        "more often than wrong</b> (with penalty 1).",
        _pred(s1={"exercise": None, "weight": None, "reps": None}, s2={"exercise": None, "reps": None}),
        {"fields.exercise.selective_score": 0.0, "fields.weight.selective_score": 0.0,
         "fields.reps.selective_score": 0.0, "log_accuracy": 0.0},
    ),
    Example(
        "always_guess", "Strategies",
        "the agent always answers, gets s1 right, and guesses a wrong exercise and a weight for s2?",
        "Exercise: (1 − 1) / 2 = 0. Weight: s1 correct, s2 guessed although invisible → (1 − 1) / 1 = 0. "
        "Coverage is 100 % but the selective scores are no better than abstaining. With accuracy-only "
        "metrics this agent would look 50-100 % good; the selective score shows the guesses cost as "
        "much as the right answers earned.",
        _pred(s2={"exercise": "seated_cable_row", "weight": {"value": 120, "unit": "lb"}}),
        {"fields.exercise.selective_score": 0.0, "fields.exercise.coverage": 1.0,
         "fields.weight.selective_score": 0.0, "fields.weight.coverage": 1.0, "log_accuracy": 0.5},
    ),
]


def run(example: Example) -> dict[str, Any]:
    """Score one example the way eval/score.py does; returns the session result."""
    from eval.score import score  # local import: score imports this package

    result = score({"example": (ground_truth(), DURATION)}, {"example": example.pred}, ["example"])
    return result["per_session"]["example"]


def lookup(result: dict[str, Any], dotted: str) -> Any:
    cur: Any = result
    for part in dotted.split("."):
        cur = cur[part]
    return cur
