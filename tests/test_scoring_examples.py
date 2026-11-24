"""The worked scenarios in eval/examples.py (also shown in docs/scoring.html) give the stated numbers."""

import pytest

from eval.examples import EXAMPLES, ground_truth, lookup, run
from workout_log.validate import validate_log


@pytest.mark.parametrize("example", EXAMPLES, ids=[e.id for e in EXAMPLES])
def test_example(example):
    result = run(example)
    for path, expected in example.expect.items():
        got = lookup(result, path)
        if isinstance(expected, float):
            assert got == pytest.approx(expected, abs=1e-6), path
        else:
            assert got == expected, path


@pytest.mark.parametrize("example", [e for e in EXAMPLES if e.id != "gap"], ids=lambda e: e.id)
def test_examples_are_valid_logs_except_gap(example):
    from eval.examples import DURATION

    errors = [i for i in validate_log(example.pred, DURATION) if i.level == "error"]
    assert errors == []


def test_example_ground_truth_is_valid():
    from eval.examples import DURATION

    assert [i for i in validate_log(ground_truth(), DURATION) if i.level == "error"] == []
