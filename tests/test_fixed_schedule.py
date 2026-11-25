"""Fixed-schedule baseline with a fake model (no API calls): the schedule, one call with every sheet, retries."""

import json
from pathlib import Path

import pytest

import agents.env.llm_policy as LP
import agents.fixed_schedule as FS
from agents.env import Environment, run_episode
from tests.test_llm_policy import FakeModel, _reply

REPO = Path(__file__).resolve().parent.parent
video = pytest.mark.skipif(not (REPO / "data" / "proxies" / "session_01.mp4").exists(), reason="no videos")


@pytest.fixture
def fake(monkeypatch):
    def install(replies, cap=120):
        f = FakeModel(replies)
        monkeypatch.setattr(LP, "chat", f)
        monkeypatch.setattr(FS, "provider_max_images", lambda p, m: cap)
        return f
    return install


def _policy(**kw):
    return FS.FixedSchedulePolicy(provider="fake", model="fake", **kw)


@video
def test_schedule_covers_the_session_at_the_rate():
    env = Environment("yt_aawbyS0vPhI_p1")
    sheets = _policy(fps=0.5).schedule(env)
    times = [a + i * (b - a) / (n - 1) for a, b, n in sheets for i in range(n)]
    assert times[0] == 0 and env.viewable_until - 2 < times[-1] <= env.viewable_until
    assert all(abs((t2 - t1) - 2.0) < 1e-6 for t1, t2 in zip(times, times[1:]))
    assert all(2 <= n <= 36 for *_, n in sheets)


@video
def test_one_call_with_every_sheet_then_a_retry_for_errors(fake, tmp_path):
    f = fake([
        _reply(("add_set", {"start": 100, "end": 140, "exercise": "leg_press"}),
               ("add_set", {"start": 130, "end": 150})),                     # overlaps -> error
        _reply(("add_set", {"start": 160, "end": 180}), ("finish", {})),
    ])
    env = Environment("yt_aawbyS0vPhI_p1", run_dir=tmp_path)
    log = run_episode(env, _policy())
    assert env.stop_reason == "finished" and len(log["sets"]) == 2
    first = f.requests[0]
    n_sheets = len(_policy().schedule(env))
    assert sum(p["type"] == "image_url" for p in first["messages"][1]["content"]) == n_sheets
    assert {t["function"]["name"] for t in first["tools"]} <= {"add_set", "update_set", "delete_set",
                                                               "label_range", "update_notes", "finish"}
    assert "failed" in f.requests[1]["messages"][-1]["content"]
    assert env.meter.steps == 2


@video
def test_too_many_sheets_for_the_provider_is_an_error(fake, tmp_path):
    fake([], cap=3)
    env = Environment("yt_aawbyS0vPhI_p1", run_dir=tmp_path)
    env.start()
    with pytest.raises(ValueError, match="image limit"):
        _policy().run(env)
