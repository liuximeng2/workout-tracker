"""LLMPolicy control flow with a fake model (no API calls): tool execution, images, memory, stops."""

import json
from pathlib import Path

import pytest

import agents.env.llm_policy as LP
from agents.env import Budget, Environment, run_episode
from agents.env.memory import ImageMemory
from agents.providers import ChatResult

REPO = Path(__file__).resolve().parent.parent
video = pytest.mark.skipif(not (REPO / "data" / "proxies" / "session_01.mp4").exists(), reason="no videos")


def _reply(*calls, text=""):
    tcs = [{"id": f"c{i}", "name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}
           for i, (n, a) in enumerate(calls)]
    msg = {"role": "assistant", "content": text}
    if tcs:
        msg["tool_calls"] = [{"id": t["id"], "type": "function", "function": {"name": t["name"], "arguments": t["arguments"]}}
                             for t in tcs]
    return ChatResult(provider="fake", model="fake", text=text, input_tokens=1000, output_tokens=50,
                      reasoning_tokens=0, latency_s=0.01, cost_usd=0.001, finish_reason="tool_calls" if tcs else "stop",
                      tool_calls=tcs, message=msg)


class FakeModel:
    """Replays scripted replies and records every request it got."""

    def __init__(self, replies):
        self.replies, self.requests = list(replies), []

    def __call__(self, provider, model, messages, **kw):
        self.requests.append({"messages": messages, **kw})
        return self.replies.pop(0) if self.replies else _reply(text="done")


@pytest.fixture
def fake(monkeypatch):
    def install(replies):
        f = FakeModel(replies)
        monkeypatch.setattr(LP, "chat", f)
        monkeypatch.setattr(LP, "provider_max_images", lambda p, m: 120)
        return f
    return install


def _policy(**kw):
    return LP.LLMPolicy(LP.LLMConfig(provider="fake", model="fake", **kw))


@video
def test_tools_run_and_images_follow_in_a_user_message(fake, tmp_path):
    f = fake([
        _reply(("contact_sheet", {"t_start": 0, "t_end": 300, "n_frames": 4}), ("view_frame", {"t": 200})),
        _reply(("add_set", {"start": 180, "end": 222, "exercise": "barbell_bench_press", "equipment": "barbell"})),
        _reply(("finish", {})),
    ])
    env = Environment("session_01", run_dir=tmp_path)
    log = run_episode(env, _policy())
    assert env.stop_reason == "finished" and len(log["sets"]) == 1
    second = f.requests[1]["messages"]
    tool_msgs = [m for m in second if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_msgs] == ["c0", "c1"]
    user = second[-1]["content"]
    assert [p["type"] for p in user].count("image_url") == 2
    assert not any(k.startswith("_") for p in user for k in p)   # bookkeeping never reaches the API
    assert "=== STATE ===" in user[-1]["text"]
    assert f.requests[0]["tools"][0]["type"] == "function"
    assert env.meter.steps == 3 and env.meter.usd == pytest.approx(0.003)


@video
def test_bad_json_and_tool_errors_are_reported_back(fake, tmp_path):
    f = fake([_reply(("view_frame", "{not json"), ("add_set", {"start": 5, "end": 4})), _reply(("finish", {}))])
    env = Environment("session_01", run_dir=tmp_path)
    run_episode(env, _policy())
    tool_msgs = [m for m in f.requests[1]["messages"] if m["role"] == "tool"]
    assert "not valid JSON" in tool_msgs[0]["content"]
    assert tool_msgs[1]["content"].startswith("Error:")


@video
def test_idle_turns_stop_or_remind(fake, tmp_path):
    fake([_reply(text="thinking..."), _reply(text="still thinking")])
    env = Environment("session_01", run_dir=tmp_path)
    run_episode(env, _policy(stop_after_idle_turns=2))
    assert env.stop_reason == "idle" and env.meter.steps == 2

    f = fake([_reply(text="hmm"), _reply(text="hmm"), _reply(text="hmm"), _reply(("finish", {}))])
    env = Environment("session_01", run_dir=tmp_path)
    run_episode(env, _policy(stop_after_idle_turns=None))
    assert env.stop_reason == "finished" and env.meter.steps == 4
    assert "didn't call a tool" in f.requests[1]["messages"][-1]["content"]


@video
def test_step_budget_is_a_hard_stop(fake, tmp_path):
    fake([_reply(("view_frame", {"t": t})) for t in range(10)])
    env = Environment("session_01", budget=Budget(steps=3), run_dir=tmp_path)
    run_episode(env, _policy())
    assert env.stop_reason == "budget_steps" and env.meter.steps == 3


@video
def test_memory_keeps_at_most_max_images(fake, tmp_path):
    f = fake([_reply(*[("view_frame", {"t": 10 * i + j}) for j in range(3)]) for i in range(5)] + [_reply(("finish", {}))])
    env = Environment("session_01", run_dir=tmp_path)
    run_episode(env, _policy(max_images=6, drop_batch=2))
    for req in f.requests:
        n = sum(1 for m in req["messages"] if isinstance(m["content"], list)
                for p in m["content"] if p["type"] == "image_url")
        assert n <= 6
    last = f.requests[-1]["messages"]
    stubs = [p["text"] for m in last if isinstance(m["content"], list) for p in m["content"]
             if p["type"] == "text" and p["text"].startswith("[image #")]
    assert stubs and "removed" in stubs[0]
    assert any(e["kind"] == "memory" for e in env.trace.events)


@video
def test_too_many_images_in_one_turn_are_refused(fake, tmp_path):
    f = fake([_reply(*[("view_frame", {"t": t}) for t in range(5)]), _reply(("finish", {}))])
    env = Environment("session_01", run_dir=tmp_path)
    run_episode(env, _policy(max_images=3, drop_batch=1))
    tool_msgs = [m for m in f.requests[1]["messages"] if m["role"] == "tool"]
    assert sum("at most 3 images" in m["content"] for m in tool_msgs) == 2


def test_memory_policy_drops_oldest_in_batches():
    msgs = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}, "_image_id": f"#{i}",
                                          "_caption": f"frame {i}"}]} for i in range(1, 8)]
    mem = ImageMemory(max_images=6, drop_batch=2)
    assert mem.apply(msgs) == ["#1", "#2", "#3"]   # 7 > 6 -> keep 6 - 2 = 4
    assert mem.count(msgs) == 4
    assert msgs[0]["content"][0]["text"] == "[image #1 removed: frame 1]"


@video
def test_failed_model_call_counts_as_model_time(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(LP, "chat", boom)
    monkeypatch.setattr(LP, "provider_max_images", lambda p, m: 120)
    env = Environment("session_01", run_dir=tmp_path)
    run_episode(env, _policy())
    assert env.stop_reason == "model_error"
    err = next(e for e in env.trace.events if e["kind"] == "model_error")
    assert "provider down" in err["error"] and err["latency_s"] >= 0
    assert env.meter.model_s >= err["latency_s"]
