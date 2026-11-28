"""A provider's backup key takes over once the main key is out of credit."""

import openai
import pytest

import agents.providers as P


class _StatusError(openai.APIStatusError):
    def __init__(self, status: int, msg: str) -> None:  # no HTTP response to attach: skip APIError's __init__
        Exception.__init__(self, msg)
        self.status_code, self.message, self.response, self.request, self.body = status, msg, None, None, None


def _err(status: int, msg: str) -> openai.APIStatusError:
    return _StatusError(status, msg)


def test_out_of_credit_detection():
    assert P.out_of_credit(_err(402, "Payment required"))
    assert P.out_of_credit(_err(403, "Your account has insufficient credit balance"))
    assert not P.out_of_credit(_err(429, "Too many requests"))
    assert not P.out_of_credit(_err(400, "Invalid image input"))


def test_switch_then_retry(monkeypatch):
    monkeypatch.setenv("FIREWORKS_API_KEY", "main")
    monkeypatch.setenv("FIREWORKS_API_KEY_BACKUP", "backup")
    monkeypatch.setattr(P, "_ON_BACKUP", set())
    used = []

    def fake_create(provider, total_s, **kw):
        key = P.client(provider).api_key
        used.append(key)
        if key == "main":
            raise _err(402, "out of credits")
        raise RuntimeError("reached the backup key")

    monkeypatch.setattr(P, "_create", fake_create)
    with pytest.raises(RuntimeError, match="backup key"):
        P.chat("fireworks", "m", [{"role": "user", "content": "hi"}])
    assert used == ["main", "backup"]
    assert not P.switch_to_backup("fireworks")  # already on the backup
