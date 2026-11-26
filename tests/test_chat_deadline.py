"""chat() abandons a call at its total deadline, even if the client would keep waiting."""

import time

import openai
import pytest

import agents.providers as P


def test_slow_call_is_abandoned_at_the_deadline(monkeypatch):
    class Slow:
        class chat:  # noqa: N801
            class completions:  # noqa: N801
                @staticmethod
                def create(**kw):
                    time.sleep(3)

    monkeypatch.setattr(P, "client", lambda provider: Slow)
    t0 = time.perf_counter()
    with pytest.raises(openai.APITimeoutError):
        P.chat("fireworks", "m", [{"role": "user", "content": "hi"}], timeout=0.3)
    assert time.perf_counter() - t0 < 1.5
