"""Video-window policy helpers (no API calls, no uploads): windows, JSON parsing, merging across windows."""

from agents.video_windows import VideoWindowPolicy, merge_sets, parse_sets


def _policy(**kw):
    return VideoWindowPolicy(bucket="b", aws_profile="p", **kw)


def test_windows_overlap_and_cover_the_session():
    w = _policy(window_s=60, overlap_s=15).windows(200.0)
    assert w == [(0.0, 60.0), (45.0, 105.0), (90.0, 150.0), (135.0, 195.0), (180.0, 200.0)]
    assert _policy().windows(30.0) == [(0.0, 30.0)]


def test_parse_sets_tolerates_text_around_json_and_clamps():
    text = 'Sure: {"sets": [{"start": -2, "end": 70, "exercise": "barbell_squat", "equipment": "barbell"},' \
           ' {"start": 5, "end": 5}, {"end": 9}]} done'
    sets, err = parse_sets(text, 60.0)
    assert err is None and sets == [{"start": 0.0, "end": 60.0, "exercise": "barbell_squat", "equipment": "barbell"}]
    assert parse_sets("", 60.0) == ([], "no JSON in the answer")
    assert parse_sets("{not json}", 60.0)[1].startswith("bad JSON")
    assert parse_sets('{"sets": []}', 60.0) == ([], None)


def test_merge_joins_a_set_seen_in_two_windows_and_drops_tiny_ones():
    sets = [{"start": 50, "end": 60, "exercise": None, "equipment": None},            # cut by window 1's end
            {"start": 50, "end": 80, "exercise": "leg_press", "equipment": "machine"},  # whole, in window 2
            {"start": 100, "end": 101.5, "exercise": "lunge", "equipment": None},      # too short
            {"start": 120, "end": 150, "exercise": "lunge", "equipment": "dumbbell"}]
    assert merge_sets(sets, 3.0) == [
        {"start": 50, "end": 80, "exercise": "leg_press", "equipment": "machine"},
        {"start": 120, "end": 150, "exercise": "lunge", "equipment": "dumbbell"}]


def test_viewer_groups_video_windows_and_the_final_log():
    from eval.viz import turns_of
    ev = [{"kind": "model_call", "turn": 2, "t": 1}, {"kind": "video_window", "turn": 2, "window": [45, 105], "sets": []},
          {"kind": "model_call", "turn": 1, "t": 1}, {"kind": "video_window", "turn": 1, "window": [0, 60], "sets": []},
          {"kind": "tool_call", "name": "add_set", "t": 2}, {"kind": "tool_call", "name": "add_set", "t": 2}]
    turns = turns_of(ev)
    assert [t["n"] for t in turns] == [1, 2, "log"]
    assert turns[0]["video"]["window"] == [0, 60] and len(turns[2]["tools"]) == 2
