"""Video-window policy helpers (no API calls, no uploads): windows, JSON parsing, merging across windows."""

from agents.video_windows import VideoWindowPolicy, merge_sets, parse_looks, parse_sets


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
    assert [t["n"] for t in turns] == ["1", "2", "log"]
    assert turns[0]["video"]["window"] == [0, 60] and len(turns[2]["tools"]) == 2


def test_viewer_groups_rounds_and_looks_by_window():
    from eval.viz import turns_of
    look = {"kind": "video_look", "turn": "1.1", "result": "r", "duration_s": 0.1, "images": []}
    ev = [{"kind": "model_call", "turn": "2.1", "t": 1}, {"kind": "model_call", "turn": "1.1", "t": 1}, look,
          {"kind": "video_window", "turn": "2.1", "window": [45, 105], "sets": []},
          {"kind": "model_call", "turn": "1.2", "t": 2},
          {"kind": "video_window", "turn": "1.2", "window": [0, 60], "sets": [{"start": 1, "end": 9}]},
          {"kind": "tool_call", "name": "add_set", "t": 3}]
    turns = turns_of(ev)
    assert [t["n"] for t in turns] == ["1.1", "1.2", "2.1", "log"]
    w1a, w1b, w2 = turns[:3]
    assert w1a["tools"] == [look] and w1a["video"]["window"] == [0, 60] and "answer" not in w1a
    assert w1b["answer"]["sets"] and w1b["n_rounds"] == 2 and w2["n_rounds"] == 1 and w2["answer"] is w2["video"]


def test_parse_looks_clamps_and_limits():
    text = 'Not sure yet. {"look": [{"start": -5, "end": 10}, {"start": 20, "end": 60}, {"start": 30, "end": 31}]}'
    assert parse_looks(text, 60.0, 2, 20.0) == [(0.0, 10.0), (30.0, 50.0)]
    assert parse_looks('{"sets": []}', 60.0, 2, 20.0) == []
    assert parse_looks("no json", 60.0, 2, 20.0) == []
    assert parse_looks('{"look": [{"start": 3, "end": 3.5}]}', 60.0, 2, 20.0) == []
