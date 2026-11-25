"""eval/efficiency.py on a hand-built trace, and eval/run.py end to end with the oracle policy (no API calls)."""

import json
from pathlib import Path

import pytest

from eval import efficiency as E
from eval.run import load_config, run

REPO = Path(__file__).resolve().parent.parent
video = pytest.mark.skipif(not (REPO / "data" / "proxies" / "session_01.mp4").exists(), reason="no videos")

GT = {  # 0-10 rest | 10-20 SET s1 | 20-30 setup | 30-40 SET s2 | 40-50 rest
    "segments": [{"start": 0, "end": 10, "label": "rest"}, {"start": 10, "end": 20, "label": "exercising"},
                 {"start": 20, "end": 30, "label": "setup"}, {"start": 30, "end": 40, "label": "exercising"},
                 {"start": 40, "end": 50, "label": "rest"}],
    "sets": [{"set_id": "s1", "start": 10, "end": 20}, {"set_id": "s2", "start": 30, "end": 40}],
}


def _img(kind, times, w=100, h=100):
    return {"id": "#", "kind": kind, "width": w, "height": h, "times": times}


TRACE = [
    {"kind": "episode_start", "t": 0},
    {"kind": "model_call", "t": 1.0, "cost_usd": 0.01},
    {"kind": "tool_call", "t": 1.5, "name": "contact_sheet", "error": False,
     "images": [_img("sheet", [0, 5, 10, 15, 20, 25, 30, 35, 40, 45], 400, 300)]},
    {"kind": "model_call", "t": 3.0, "cost_usd": 0.02},
    {"kind": "tool_call", "t": 3.5, "name": "view_frame", "error": False, "images": [_img("frame", [12.0])]},
    {"kind": "tool_call", "t": 3.5, "name": "view_frame", "error": False, "images": [_img("frame", [17.5])]},
    {"kind": "tool_call", "t": 3.6, "name": "zoom", "error": True, "images": []},
    {"kind": "tool_call", "t": 3.7, "name": "add_set", "error": False, "images": []},
    {"kind": "episode_end", "t": 4.0, "stop_reason": "finished",
     "totals": {"usd": 0.03, "steps": 2, "wall_s": 4.0, "model_s": 3.0, "tool_s": 0.6, "overhead_s": 0.4}},
]


def test_efficiency_counts():
    e = E.episode_efficiency(TRACE)
    assert e["usd"] == 0.03 and e["steps"] == 2 and e["stop_reason"] == "finished"
    assert e["tool_calls"] == 5 and e["tool_errors"] == 1
    assert e["tool_calls_by_name"] == {"contact_sheet": 1, "view_frame": 2, "zoom": 1, "add_set": 1}
    assert e["images_sent"] == 3
    assert e["frames_viewed"] == 12 and e["frames_by_kind"] == {"sheet": 10, "frame": 2, "zoom": 0}
    assert e["megapixels_sent"] == pytest.approx((400 * 300 + 2 * 100 * 100) / 1e6)
    assert e["unique_seconds_viewed"] == 12  # 0, 5, ..., 45 (10) plus 12 and 17


def test_strategy_coverage_waste_revisits_first_look():
    s = E.episode_strategy(TRACE, GT)
    # s1 gets 10, 15 (sheet) + 12, 17.5 (frames) = 4 >= 3 -> covered; s2 gets 30, 35 = 2 -> seen, not covered
    assert s["sets_covered"] == 1 and s["set_coverage"] == 0.5 and s["sets_seen"] == 2
    # rest timestamps: 0, 5, 40, 45 of 12 views
    assert s["wasted_looks"] == pytest.approx(4 / 12)
    # nothing within 1 s of an earlier view (12 vs 10: 2 s apart)
    assert s["revisits"] == 0
    assert s["first_look"][0] == {"set_id": "s1", "at": 1.5, "cost": 0.01}


def test_pool_sums_and_ratios():
    per = {"a": {"efficiency": E.episode_efficiency(TRACE), "strategy": E.episode_strategy(TRACE, GT)},
           "b": {"efficiency": E.episode_efficiency(TRACE), "strategy": E.episode_strategy(TRACE, GT)}}
    p = E.pool(per)
    assert p["total"]["usd"] == pytest.approx(0.06) and p["per_session_mean"]["steps"] == 2
    assert p["strategy"]["set_coverage"] == 0.5 and p["median_wall_s"] == 4.0


@video
def test_run_with_oracle_scores_perfectly(tmp_path):
    cfg = load_config(REPO / "configs" / "oracle.yaml")
    run_dir = run(cfg, out_root=tmp_path)
    m = json.loads((run_dir / "metrics.json").read_text())
    h = m["repeats"][0]
    assert h["label_acc"] == pytest.approx(1.0) and h["set_f1"] == 1.0 and h["log_acc"] == 1.0
    assert h["exercise_score"] == 1.0 and h["weight_score"] == 1.0
    assert h["usd_per_session"] == 0 and h["frames_per_session"] == 0
    sessions = m["config"]["sessions"]
    assert len(list((run_dir / "rep1" / "predictions").glob("*.json"))) == len(sessions)
    assert len(list((run_dir / "rep1" / "traces").glob("*.jsonl"))) == len(sessions)
    assert (run_dir / "config.yaml").exists()
    viz = run_dir / "rep1" / "viz"
    assert (viz / "index.html").exists() and len(list(viz.glob("*.html"))) == len(sessions) + 1
    page = (viz / f"{sessions[0]}.html").read_text()
    assert "Timeline and where it looked" in page and "<script>" in page


def test_turns_group_tool_calls_under_their_model_call():
    from eval.viz import turns_of
    events = [{"kind": "tool_call", "name": "contact_sheet"},                       # scripted, before any model call
              {"kind": "model_call", "turn": 1}, {"kind": "tool_call", "name": "add_set"},
              {"kind": "memory", "dropped": ["#1"], "kept": 4},
              {"kind": "model_call", "turn": 2}, {"kind": "model_error", "error": "x"}]
    t = turns_of(events)
    assert [x["n"] for x in t] == [0, 1, 2]
    assert [c["name"] for c in t[0]["tools"]] == ["contact_sheet"] and t[0]["model"] is None
    assert len(t[1]["tools"]) == 1 and len(t[1]["memory"]) == 1 and len(t[2]["errors"]) == 1
