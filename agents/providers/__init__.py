"""OpenAI-compatible model clients for Sail and Fireworks, with tokens, cost and timing per call.

    from agents.providers import chat
    r = chat("sail", "moonshotai/Kimi-K3.1-Pro", messages, max_tokens=500)
    r.text, r.input_tokens, r.output_tokens, r.cost_usd, r.latency_s

Keys come from .env at the repo root (SAIL_API_KEY, FIREWORKS_API_KEY).
"""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
import openai
from openai import OpenAI

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    key_env: str
    max_images_default: int  # per request, counting earlier turns
    backup_key_env: str | None = None  # used once the main key is out of credit


PROVIDERS = {
    "sail": Provider("sail", "https://api.sailresearch.com/v1", "SAIL_API_KEY", 20),
    "fireworks": Provider("fireworks", "https://api.fireworks.ai/inference/v1", "FIREWORKS_API_KEY", 120,
                          "FIREWORKS_API_KEY_BACKUP"),
}

# Per-request image caps that differ from the provider default (Sail docs, images page).
MAX_IMAGES = {
    ("sail", "deepseek-ai/DeepSeek-V4.1-Flash-1017"): 6,
    ("sail", "zai-org/GLM-5.3-Flash"): 8,
}

# Fireworks doesn't report prices through its API; USD per 1M tokens (input, cached input, output) from the
# model library pages, 2026-11-24 (cached None = billed at the input price). Sail prices come from GET /v1/models.
FIREWORKS_PRICES = {
    "accounts/fireworks/models/kimi-k3": (2.00, 0.20, 10.00),
    "accounts/fireworks/models/qwen3p8-max": (2.00, 0.25, 6.00),  # cached quoted as ~0.22-0.25; upper end
    "accounts/fireworks/models/glm-5p3-flash": (0.15, 0.03, 0.50),
    "accounts/fireworks/models/deepseek-v4p1-flash": (0.30, 0.006, 1.20),
    "accounts/fireworks/models/deepseek-v4p1-flash-1017": (0.30, 0.006, 1.20),
    "accounts/fireworks/models/minimax-m3p1-flash": (0.15, None, 0.60),
    "accounts/fireworks/models/ember-1": (3.00, None, 15.00),
    "accounts/fireworks/models/hy4-flash": (0.07, 0.003, 0.281),  # model page, 2026-11-27
}


# Providers whose main key ran out of credit in this process: their calls go to the backup key from then on.
_ON_BACKUP: set[str] = set()
_CREDIT_WORDS = ("credit", "balance", "quota", "billing", "payment", "insufficient funds")


def out_of_credit(e: Exception) -> bool:
    """An error saying the account can't pay (HTTP 402, or a 4xx that names credit, balance or billing)."""
    status = getattr(e, "status_code", None)
    return status == 402 or (status in (401, 403, 429) and any(w in str(e).lower() for w in _CREDIT_WORDS))


def switch_to_backup(provider: str) -> bool:
    """Send this provider's later calls to its backup key. False if it has none, or already uses it."""
    p = PROVIDERS[provider]
    if provider in _ON_BACKUP or not p.backup_key_env or not os.environ.get(p.backup_key_env):
        return False
    _ON_BACKUP.add(provider)
    print(f"[providers] {provider}: {p.key_env} is out of credit; switching to {p.backup_key_env}", flush=True)
    return True


def client(provider: str) -> OpenAI:
    return _client(provider, provider in _ON_BACKUP)


@cache
def _client(provider: str, backup: bool) -> OpenAI:
    p = PROVIDERS[provider]
    env = p.backup_key_env if backup else p.key_env
    key = os.environ.get(env or "")
    if not key:
        raise RuntimeError(f"{env} is not set (add it to .env at the repo root)")
    # Retries are done in chat() so every attempt and wait is recorded (wall-clock is a headline metric).
    return OpenAI(base_url=p.base_url, api_key=key, timeout=300, max_retries=0)


@cache
def models(provider: str) -> dict[str, dict[str, Any]]:
    """model id -> metadata as reported by the provider's GET /v1/models."""
    return {m.id: m.model_dump() for m in client(provider).models.list()}


def price(provider: str, model: str, tier: str = "asap") -> tuple[float, float] | None:
    """(input, output) USD per 1M tokens, or None if unknown."""
    if provider == "sail":
        p = (models("sail").get(model, {}).get("pricing_usd_per_million_tokens") or {}).get(tier)
        return (p["input"], p["output"]) if p else None
    p = FIREWORKS_PRICES.get(model)
    return (p[0], p[2]) if p else None


def max_images(provider: str, model: str) -> int:
    return MAX_IMAGES.get((provider, model), PROVIDERS[provider].max_images_default)


@dataclass
class ChatResult:
    provider: str
    model: str
    text: str
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int | None
    latency_s: float
    cost_usd: float | None
    finish_reason: str | None
    raw_usage: dict[str, Any] = field(default_factory=dict)
    cached_tokens: int | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # [{"id", "name", "arguments" (JSON string)}]
    reasoning: str | None = None           # reasoning text, if the provider returns it
    message: dict[str, Any] = field(default_factory=dict)  # assistant message to append to the conversation
    attempts: list[dict[str, Any]] = field(default_factory=list)  # failed attempts before the answer
    retry_wait_s: float = 0.0              # time spent in failed attempts and backoff (included in latency_s)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


MAX_ATTEMPTS = 4
RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}


def _retry_after(e: Exception) -> float | None:
    headers = getattr(getattr(e, "response", None), "headers", None) or {}
    try:
        return float(headers.get("retry-after")) if headers.get("retry-after") else None
    except ValueError:
        return None


# Model requests run here so a call can be abandoned at its deadline: the client's timeout only limits the
# silence between bytes, so a response that trickles in can run far past it (seen: one call hung for 70 min).
_CALLS = ThreadPoolExecutor(max_workers=32, thread_name_prefix="chat")
DEFAULT_TOTAL_TIMEOUT_S = 600.0


class CallDeadline(openai.APITimeoutError):
    """The whole call ran past its deadline (an APITimeoutError, so callers treat it as the hard stop)."""

    def __init__(self, seconds: float) -> None:  # no request object to attach: skip APIError's __init__
        Exception.__init__(self, f"model call exceeded its {seconds:.0f}s deadline")
        self.message, self.request, self.body, self.code, self.param, self.type = str(self), None, None, None, None, None


def _create(provider: str, total_s: float, **kwargs: Any) -> Any:
    """chat.completions.create with a hard limit on the whole call (raises openai.APITimeoutError)."""
    fut = _CALLS.submit(client(provider).chat.completions.create, **kwargs)
    try:
        return fut.result(timeout=total_s)
    except FutureTimeout:
        fut.cancel()  # a running request can't be interrupted; its thread ends when the server lets go
        raise CallDeadline(total_s) from None


def chat(provider: str, model: str, messages: list[dict[str, Any]], **kwargs: Any) -> ChatResult:
    """One chat completion. Retries capacity / server errors itself (up to MAX_ATTEMPTS), recording each
    failed attempt and the waiting time; a timeout is not retried (it is the wall-clock hard stop)."""
    t0 = time.perf_counter()
    attempts: list[dict[str, Any]] = []
    deadline = kwargs.get("timeout")
    for attempt in range(1, MAX_ATTEMPTS + 1):
        a0 = time.perf_counter()
        try:
            if deadline is not None:
                kwargs["timeout"] = max(1.0, deadline - (a0 - t0))
            resp = _create(provider, kwargs.get("timeout") or DEFAULT_TOTAL_TIMEOUT_S, model=model,
                           messages=messages, **kwargs)
            break
        except openai.APITimeoutError:
            raise
        except (openai.APIConnectionError, openai.APIStatusError) as e:
            status = getattr(e, "status_code", None)
            if out_of_credit(e) and switch_to_backup(provider):
                attempts.append({"attempt": attempt, "status": status, "error": f"out of credit: {str(e)[:200]}",
                                 "attempt_s": round(time.perf_counter() - a0, 3), "wait_s": 0, "switched_key": True})
                continue
            retryable = isinstance(e, openai.APIConnectionError) or status in RETRYABLE_STATUS
            wait = min(30.0, _retry_after(e) or 2.0 ** attempt)
            attempts.append({"attempt": attempt, "status": status, "error": f"{type(e).__name__}: {str(e)[:300]}",
                             "attempt_s": round(time.perf_counter() - a0, 3), "wait_s": wait if retryable else 0})
            if not retryable or attempt == MAX_ATTEMPTS:
                e.attempts = attempts  # type: ignore[attr-defined]
                raise
            if deadline is not None and (time.perf_counter() - t0) + wait >= deadline:
                raise openai.APITimeoutError(request=e.request) from e  # type: ignore[arg-type]
            time.sleep(wait)
    latency = time.perf_counter() - t0
    retry_wait = (a0 - t0) if attempts else 0.0
    u = resp.usage.model_dump() if resp.usage else {}
    inp, out = u.get("prompt_tokens") or 0, u.get("completion_tokens") or 0
    reasoning = (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
    pr = price(provider, model, kwargs.get("service_tier") or "asap")
    choice = resp.choices[0]
    msg = choice.message
    extra = msg.model_extra or {}
    reasoning_text = extra.get("reasoning_content") or extra.get("reasoning")
    calls = [{"id": tc.id, "name": tc.function.name, "arguments": tc.function.arguments or "{}"}
             for tc in (msg.tool_calls or [])]
    message: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
    if calls:
        message["tool_calls"] = [{"id": c["id"], "type": "function",
                                  "function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls]
    if isinstance(reasoning_text, str) and reasoning_text:
        message["reasoning_content"] = reasoning_text  # some reasoning models need it back on the next turn
    cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
    if pr is None:
        cost = None
    else:
        cached_price = _cached_price(provider, model, kwargs.get("service_tier") or "asap")
        billed_cached = (cached or 0) if cached_price is not None else 0
        cost = ((inp - billed_cached) * pr[0] + billed_cached * (cached_price or 0) + out * pr[1]) / 1e6
    return ChatResult(
        provider=provider, model=model, text=msg.content or "",
        input_tokens=inp, output_tokens=out, reasoning_tokens=reasoning, latency_s=latency,
        cost_usd=cost, finish_reason=choice.finish_reason, raw_usage=u, cached_tokens=cached,
        tool_calls=calls, reasoning=reasoning_text if isinstance(reasoning_text, str) else None, message=message,
        attempts=attempts, retry_wait_s=retry_wait,
    )


def _cached_price(provider: str, model: str, tier: str) -> float | None:
    """USD per 1M cached input tokens; None = cached tokens billed at the input price."""
    if provider == "fireworks":
        p = FIREWORKS_PRICES.get(model)
        return p[1] if p else None
    if provider != "sail":
        return None
    p = (models("sail").get(model, {}).get("pricing_usd_per_million_tokens") or {}).get(tier) or {}
    return p.get("cached_input")
