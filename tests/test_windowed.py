"""WindowedPolicy: windows, frame times, the rendered prompt, and the per-window loop with a fake model."""

import itertools
import json

import pytest

from agents.env import Budget, Environment
from agents.env import frames as F
from agents.env.llm_policy import build_system_prompt
from agents.providers import ChatResult
from agents.windowed import VISION_STEP, WindowedPolicy

SID = "yt_aawbyS0vPhI_p1"
needs_video = pytest.mark.skipif(not F.REPO_ROOT.joinpath("data/proxies", f"{SID}.mp4").exists(),
                                 reason="proxies not available")


def policy(**kw):
    return WindowedPolicy(provider="fireworks", model="m", modality="sheets", **kw)


def test_windows_cover_the_session_with_overlap():
    p = policy(window_s=60)
    w = p.windows(130.0)
    assert w[0] == (0.0, 60.0) and w[1] == (48.0, 108.0) and w[-1][1] == 130.0
    assert all(b2 < b1 + 60 and a2 < b1 for (_, b1), (a2, b2) in itertools.pairwise(w))


def test_frame_times_follow_fps():
    p = policy(fps=2)
    t = p.frame_times(10.0, 40.0)
    assert len(t) == 60 and t[0] == 10.0 and t[1] == 10.5 and t[-1] == 39.5


def test_video_arm_needs_a_bucket():
    with pytest.raises(ValueError):
        WindowedPolicy(provider="fireworks", model="m", modality="video")


@needs_video
@pytest.mark.parametrize("vision", [True, False])
def test_prompt_renders_for_both_arms(vision):
    env = Environment(SID, budget=Budget(usd=1.0))
    for view in ("as a video clip", "as contact sheets of up to 30 frames each"):
        s = build_system_prompt(env, "system_final.md", 0, how_to_work="how_to_work_windowed.md", window_s=60,
                                overlap_s=12, window_view=view, fps=2, vision_step=VISION_STEP if vision else "")
        assert "{" not in s and "windows of 60 s that overlap by 12 s" in s and view in s
        assert ("look closer" in s) == vision and "next_window" in s and "contact_sheet(t_start" not in s


def _reply(calls):
    tc = [{"id": f"c{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(calls)]
    msg = {"role": "assistant", "content": "", "tool_calls": [
        {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}} for c in tc]}
    return ChatResult(provider="fireworks", model="m", text="", input_tokens=10, output_tokens=5, reasoning_tokens=None,
                      latency_s=0.01, cost_usd=0.0, finish_reason="tool_calls", tool_calls=tc, message=msg)


@needs_video
def test_sheet_arm_loop_logs_and_moves_on(monkeypatch, tmp_path):
    seen = []

    def fake_chat(provider, model, messages, **kw):
        seen.append(messages)
        user = messages[1]["content"]
        assert sum(p["type"] == "image_url" for p in user) == 4  # 120 frames -> 4 sheets of 30
        if len(messages) == 2:
            return _reply([("add_set", {"start": 24.0, "end": 54.0, "exercise": None})])
        return _reply([("next_window", {})])

    monkeypatch.setattr("agents.env.llm_policy.chat", fake_chat)
    env = Environment(SID, budget=Budget(usd=1.0), run_dir=tmp_path,
                      tools=["add_set", "update_set", "delete_set", "update_notes", "next_window", "contact_sheet"])
    p = policy(window_s=60, vision_tools=False)
    monkeypatch.setattr(p, "windows", lambda d: [(0.0, 60.0), (48.0, 108.0)])
    env.start()
    assert p.run(env) == "finished"
    assert len(env.draft.to_log(SID)["sets"]) == 1
    assert len(seen) == 4  # two turns per window: add_set, then next_window
    windows = [e for e in env.trace.events if e["kind"] == "window"]
    assert [w["n_sheets"] for w in windows] == [4, 4] and windows[0]["n_frames"] == 120


@needs_video
def test_repeated_model_failures_stop_the_episode(monkeypatch, tmp_path):
    def broken_chat(provider, model, messages, **kw):
        raise RuntimeError("provider down")

    monkeypatch.setattr("agents.env.llm_policy.chat", broken_chat)
    env = Environment(SID, budget=Budget(usd=1.0), run_dir=tmp_path,
                      tools=["add_set", "update_set", "delete_set", "update_notes", "next_window"])
    p = policy(window_s=60, vision_tools=False, max_failed_windows=2)
    env.start()
    assert p.run(env) == "model_error"
    assert sum(e["kind"] == "window" for e in env.trace.events) == 2


@needs_video
def test_outage_is_waited_out_not_skipped(monkeypatch, tmp_path):
    calls = {"n": 0}

    def flaky_chat(provider, model, messages, **kw):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise RuntimeError("InternalServerError: Error code: 503")
        return _reply([("next_window", {})])

    monkeypatch.setattr("agents.env.llm_policy.chat", flaky_chat)
    env = Environment(SID, budget=Budget(usd=1.0), run_dir=tmp_path,
                      tools=["add_set", "update_set", "delete_set", "update_notes", "next_window"])
    p = policy(window_s=60, vision_tools=False, outage_waits_s=(0, 0, 0))
    monkeypatch.setattr(p, "windows", lambda d: [(0.0, 60.0)])
    env.start()
    assert p.run(env) == "finished"
    kinds = [e["kind"] for e in env.trace.events]
    assert kinds.count("outage_wait") == 2 and kinds.count("model_call") == 1


@needs_video
def test_bad_request_is_not_retried(monkeypatch, tmp_path):
    def bad_chat(provider, model, messages, **kw):
        raise RuntimeError("BadRequestError: Error code: 400 - Invalid image or video input")

    monkeypatch.setattr("agents.env.llm_policy.chat", bad_chat)
    env = Environment(SID, budget=Budget(usd=1.0), run_dir=tmp_path,
                      tools=["add_set", "update_set", "delete_set", "update_notes", "next_window"])
    p = policy(window_s=60, vision_tools=False, max_failed_windows=1, outage_waits_s=(0,))
    env.start()
    assert p.run(env) == "model_error"
    assert not any(e["kind"] == "outage_wait" for e in env.trace.events)


@needs_video
def test_stalled_call_is_retried_and_not_charged(monkeypatch, tmp_path):
    import openai
    calls = {"n": 0}

    def stalling_chat(provider, model, messages, **kw):
        calls["n"] += 1
        assert kw["timeout"] == 5.0
        if calls["n"] == 1:
            raise openai.APITimeoutError.__new__(openai.APITimeoutError)
        return _reply([("next_window", {})])

    monkeypatch.setattr("agents.env.llm_policy.chat", stalling_chat)
    env = Environment(SID, budget=Budget(usd=1.0, wall_s=3600), run_dir=tmp_path,
                      tools=["add_set", "update_set", "delete_set", "update_notes", "next_window"])
    p = policy(window_s=60, vision_tools=False, call_timeout_s=5.0, outage_waits_s=(0,))
    monkeypatch.setattr(p, "windows", lambda d: [(0.0, 60.0)])
    env.start()
    assert p.run(env) == "finished"
    kinds = [e["kind"] for e in env.trace.events]
    assert kinds.count("outage_wait") == 1 and kinds.count("model_call") == 1
