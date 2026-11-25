"""Provider client retries: failed attempts and waits are recorded; timeouts are not retried. No API calls."""

from types import SimpleNamespace

import httpx2 as httpx  # the HTTP library this openai release is built on
import openai
import pytest

import agents.providers as P


class _Usage:
    def model_dump(self):
        return {"prompt_tokens": 100, "completion_tokens": 10}


def _resp():
    msg = SimpleNamespace(content="ok", tool_calls=None, model_extra={})
    return SimpleNamespace(usage=_Usage(), choices=[SimpleNamespace(message=msg, finish_reason="stop")])


def _status(code, retry_after=None):
    headers = {"retry-after": str(retry_after)} if retry_after is not None else {}
    r = httpx.Response(code, headers=headers, request=httpx.Request("POST", "http://x"))
    return openai.APIStatusError("busy", response=r, body=None)


class FakeClient:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kw):
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return o


@pytest.fixture
def patch(monkeypatch):
    sleeps = []
    monkeypatch.setattr(P.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(P, "price", lambda *a, **k: (1.0, 2.0))

    def install(outcomes):
        fake = FakeClient(outcomes)
        monkeypatch.setattr(P, "client", lambda provider: fake)
        return sleeps
    return install


def test_retries_capacity_errors_and_records_them(patch):
    sleeps = patch([_status(503, retry_after=3), _status(429), _resp()])
    r = P.chat("fireworks", "m", [])
    assert r.text == "ok"
    assert [a["status"] for a in r.attempts] == [503, 429]
    assert sleeps == [3.0, 4.0]          # Retry-After honoured, then 2 ** attempt
    assert r.retry_wait_s >= 0


def test_non_retryable_status_raises_immediately(patch):
    patch([_status(400)])
    with pytest.raises(openai.APIStatusError) as e:
        P.chat("fireworks", "m", [])
    assert e.value.attempts[0]["status"] == 400 and e.value.attempts[0]["wait_s"] == 0


def test_gives_up_after_max_attempts(patch):
    sleeps = patch([_status(503)] * P.MAX_ATTEMPTS)
    with pytest.raises(openai.APIStatusError):
        P.chat("fireworks", "m", [])
    assert len(sleeps) == P.MAX_ATTEMPTS - 1


def test_timeout_is_not_retried(patch):
    patch([openai.APITimeoutError(request=httpx.Request("POST", "http://x"))])
    with pytest.raises(openai.APITimeoutError):
        P.chat("fireworks", "m", [], timeout=5)
