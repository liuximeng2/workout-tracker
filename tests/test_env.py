"""Environment core (M1): draft log, tools and caps, parallel calls, budget hard stop, trace. No API calls."""

import json
from pathlib import Path

import pytest

from agents.env import Budget, DraftLog, Environment, ScriptedPolicy, ToolError, run_episode
from agents.env import frames as F
from eval.score import load_ground_truth, score
from schema.validate import validate_log, vocabulary

REPO = Path(__file__).resolve().parent.parent
HAS_VIDEO = (REPO / "data" / "proxies" / "session_01.mp4").exists()
video = pytest.mark.skipif(not HAS_VIDEO, reason="proxy videos not available")


# ---- draft log --------------------------------------------------------------------------------

def _draft():
    return DraftLog(100.0, vocabulary())


def test_draft_starts_as_rest_and_paints_sets():
    d = _draft()
    s = d.add_set(10, 30, exercise="barbell_squat", equipment="barbell", per_side_lb=45, reps=8)
    assert s.set_id == "s1"
    assert [(a, b, lab) for a, b, lab, _ in d.segments] == [(0, 10, "rest"), (10, 30, "exercising"), (30, 100, "rest")]
    d.label_range(5, 10, "setup")
    log = d.to_log("x")
    assert [i for i in validate_log(log, 100.0) if i.level == "error"] == []
    assert log["sets"][0]["weight"] == {"per_side": 45.0, "unit": "lb"}


def test_draft_rejects_overlaps_and_painting_over_sets():
    d = _draft()
    d.add_set(10, 30)
    with pytest.raises(ToolError, match="overlaps s1"):
        d.add_set(25, 40)
    with pytest.raises(ToolError, match="overlaps s1"):
        d.label_range(0, 15, "setup")


def test_draft_update_moves_and_delete_repaints_rest():
    d = _draft()
    d.add_set(10, 30)
    d.update_set("s1", start=40, end=50, reps=5)
    assert [(a, b, lab) for a, b, lab, _ in d.segments] == [(0, 40, "rest"), (40, 50, "exercising"), (50, 100, "rest")]
    d.delete_set("s1")
    assert d.segments == [[0.0, 100.0, "rest", None]]  # adjacent rest merged back into one


@pytest.mark.parametrize("fields,msg", [
    ({"exercise": "jumping_jacks"}, "not in the vocabulary"),
    ({"equipment": "barbell", "weight_lb": 135}, "per_side_lb"),
    ({"weight_lb": 20, "per_side_lb": 10}, "not both"),
    ({"reps": -1}, "non-negative"),
    ({"reps": 2.5}, "integer"),
    ({"equipment": "rocket"}, "equipment must be one of"),
])
def test_draft_validates_fields(fields, msg):
    with pytest.raises(ToolError, match=msg):
        _draft().add_set(10, 30, **fields)


def test_draft_rejects_out_of_range_and_short_sets():
    with pytest.raises(ToolError, match="within"):
        _draft().add_set(90, 120)
    with pytest.raises(ToolError, match="at least"):
        _draft().add_set(10, 10.5)


# ---- tools on real video ----------------------------------------------------------------------

@video
def test_contact_sheet_times_size_and_caps(tmp_path):
    env = Environment("session_01", run_dir=tmp_path)
    r = env.call("contact_sheet", {"t_start": 100, "t_end": 160, "n_frames": 7, "cols": 4, "tile_long_side": 200})
    assert not r.error, r.text
    im = r.images[0]
    assert im.times == pytest.approx([100, 110, 120, 130, 140, 150, 160])
    assert max(im.image.size) <= 2048
    too_big = env.call("contact_sheet", {"t_start": 0, "t_end": 60, "n_frames": 36, "cols": 2, "tile_long_side": 480})
    assert too_big.error and "2048" in too_big.text
    too_many = env.call("contact_sheet", {"t_start": 0, "t_end": 60, "n_frames": 40})
    assert too_many.error and "between 2 and 36" in too_many.text


@video
def test_view_frame_and_zoom_use_proxy_and_source(tmp_path):
    env = Environment("session_01", run_dir=tmp_path)
    f = env.call("view_frame", {"t": 200, "long_side": 960})
    assert not f.error and max(f.images[0].image.size) == 960
    z = env.call("zoom", {"t": 200, "box": [0.25, 0.25, 0.75, 0.75], "long_side": 1024})
    assert not z.error, z.text
    # the crop comes from the full-resolution source: half of it in each direction
    src_w, src_h = F.source_frame("session_01", 200).size
    assert z.images[0].image.size == (round(src_w / 2), round(src_h / 2))
    bad = env.call("zoom", {"t": 200, "box": [0.5, 0.5, 0.4, 0.9]})
    assert bad.error


@video
def test_errors_are_returned_not_raised(tmp_path):
    env = Environment("session_01", run_dir=tmp_path, tools=("view_frame", "finish"))
    assert env.call("add_set", {"start": 1, "end": 5}).error           # not enabled
    assert env.call("view_frame", {"t": "soon"}).error
    assert env.call("view_frame", {"t": 99999}).error
    assert env.call("finish", {}).finish
    assert env.call("view_frame", {"t": 10}).error                     # after finish


@video
def test_parallel_turn_is_charged_once(tmp_path):
    env = Environment("session_01", run_dir=tmp_path)
    turn = [("contact_sheet", {"t_start": a, "t_end": a + 60, "n_frames": 9, "cols": 3, "tile_long_side": 160})
            for a in (0, 300, 600, 900)]
    results = env.call_many(turn)
    assert all(not r.error for r in results)
    per_call = sum(e["duration_s"] for e in env.trace.events if e["kind"] == "tool_call")
    assert env.meter.tool_s < per_call  # charged the turn's wall time, not the sum of the calls


@video
def test_letterbox_is_removed_and_matches_source_aspect():
    # YouTube: 16:9 source in a 960x720 proxy -> 90 px black bars top and bottom
    assert F.content_box("yt_8WUpBmG8iXM", 10) == (0, 90, 960, 630)
    img = F.proxy_frame("yt_8WUpBmG8iXM", 10)
    src = F.source_frame("yt_8WUpBmG8iXM", 10)
    assert img.size == (960, 540)
    assert abs(img.size[0] / img.size[1] - src.size[0] / src.size[1]) < 0.01


# ---- budget -----------------------------------------------------------------------------------

def test_budget_hard_stop_on_steps_and_usd():
    from agents.env import Meter
    m = Meter(Budget(usd=0.05, steps=3))
    m.charge_model(0.02, 1.0, 100, 10)
    assert m.exceeded() is None
    m.charge_model(0.04, 1.0, 100, 10)
    assert m.exceeded() == "budget_usd"
    m2 = Meter(Budget(steps=1))
    m2.charge_model(None, 1.0, 1, 1)
    assert m2.exceeded() == "budget_steps" and m2.usd_unknown_calls == 1


@video
def test_scripted_policy_stops_at_wall_budget(tmp_path):
    env = Environment("session_01", budget=Budget(wall_s=0.0), run_dir=tmp_path)
    log = run_episode(env, ScriptedPolicy([[("view_frame", {"t": 1})]]))
    assert env.stop_reason == "budget_wall"
    assert log["sets"] == []
    assert not any(e["kind"] == "tool_call" for e in env.trace.events)


# ---- a whole scripted episode -----------------------------------------------------------------

@video
def test_scripted_episode_gives_valid_scored_log_and_trace(tmp_path):
    gt = load_ground_truth(REPO / "data" / "annotations")["session_01"][0]
    first = gt["sets"][:3]
    plan = [
        [("contact_sheet", {"t_start": 0, "t_end": 600, "n_frames": 16}), ("view_frame", {"t": 200})],
        [("add_set", {"start": s["start"], "end": s["end"], "exercise": s["exercise"], "equipment": s["equipment"],
                      "reps": s["reps"]}) for s in first],
        [("update_notes", {"text": "bench press, plates loaded between sets"}), ("finish", {})],
        [("view_frame", {"t": 5})],  # never runs: the episode finished
    ]
    env = Environment("session_01", run_dir=tmp_path)
    log = run_episode(env, ScriptedPolicy(plan), {"note": "test"})
    assert env.stop_reason == "finished"
    assert len(log["sets"]) == 3
    assert [i for i in validate_log(log, env.duration) if i.level == "error"] == []

    events = [json.loads(line) for line in (tmp_path / "traces" / "session_01.jsonl").read_text().splitlines()]
    kinds = [e["kind"] for e in events]
    assert kinds[0] == "episode_start" and kinds[-1] == "episode_end"
    assert kinds.count("tool_call") == 7
    assert events[0]["config"]["policy"] == "scripted"
    assert len(list((tmp_path / "images" / "session_01").glob("*.jpg"))) == 2
    assert events[-1]["totals"]["tool_s"] > 0

    res = score({"session_01": (gt, env.duration)}, {"session_01": log}, ["session_01"])["per_session"]["session_01"]
    assert res["valid"] and res["sets"]["n_matched"] == 3
