"""LLMPolicy: a VLM that works the environment through native tool calling (docs/harness_plan.md, "Loop").

    policy = LLMPolicy(LLMConfig(provider="fireworks", model="accounts/fireworks/models/kimi-k3"))
    log = run_episode(Environment("session_01", budget=Budget(usd=1)), policy)

Each turn: hard-stop check -> model call -> the turn's tool calls run concurrently -> tool results as tool
messages, then one user message with the turn's images (captioned) and the state block -> image memory.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import openai

from agents.providers import ChatResult, chat
from agents.providers import max_images as provider_max_images

from . import frames as F
from .environment import Environment
from .memory import ImageMemory, strip_private
from .tools import VIEWING, ToolImage, ToolResult

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class LLMConfig:
    provider: str
    model: str
    max_images: int = 12                   # images kept in the conversation (capped by the provider's limit)
    drop_batch: int = 4
    max_tokens: int = 8000                 # per model call
    reasoning_effort: str | None = "low"
    temperature: float | None = None
    service_tier: str | None = None        # Sail: asap | balanced (flex needs the batch API)
    stop_after_idle_turns: int | None = 2  # None: never stop on idle turns, send a reminder instead
    prompt: str = "system_v2.md"
    prompt_vars: dict[str, Any] = field(default_factory=dict)  # extra {placeholders} for the prompt (see prompt_values)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _section(md: str, heading: str) -> str:
    """One '## heading' section of a markdown file, without its trailing sections."""
    lines, out, on = md.splitlines(), [], False
    for line in lines:
        if line.startswith("## "):
            on = line[3:].strip() == heading
        if on:
            out.append(line)
    return "\n".join(out).strip()


def _kg_table() -> str:
    md = (REPO_ROOT / "agents" / "README.md").read_text(encoding="utf-8")
    rows = [line for line in md.splitlines() if line.startswith("|")]
    tail = next((line for line in md.splitlines() if line.startswith("Weights not in the table")), "")
    return "\n".join(rows + ([""] + [tail] if tail else []))


def build_system_prompt(env: Environment, prompt: str, max_images: int, **extra: Any) -> str:
    guidelines = (REPO_ROOT / "data" / "annotations" / "guidelines.md").read_text(encoding="utf-8")
    strip_keys = lambda s: s.replace(" (`A`)", "").replace("Press `E` again where the second one starts. ", "")  # noqa: E731
    b = env.meter.budget
    parts = [f"${b.usd:g}" if b.usd is not None else None,
             f"{b.steps} model calls" if b.steps is not None else None,
             f"{b.wall_s:g}s wall-clock" if b.wall_s is not None else None]
    budget = ", ".join(p for p in parts if p) or "no fixed limit, but cost and time are measured and matter"
    template = (PROMPTS_DIR / prompt).read_text(encoding="utf-8")
    return template.format(
        duration=env.duration,
        activity_rules=strip_keys(_section(guidelines, "Activity labels")).replace("## ", "## Timeline: "),
        rep_rules=strip_keys(_section(guidelines, "Reps")),
        kg_table=_kg_table(),
        vocabulary=", ".join(sorted(env.vocabulary)),
        max_images=max_images,
        budget=budget,
        **extra,
    )


def prompt_values(duration: float, prompt_vars: dict[str, Any]) -> dict[str, Any]:
    """prompt_vars plus values derived from them (progressive prompts). window_s, overlap_s -> step_s,
    windows_example (the first windows), n_windows. scan_every_s -> scan_sheet_s, scan_n (one coarse sheet).
    focus_fps -> focus_span_s, focus_n (one dense sheet)."""
    out = dict(prompt_vars)
    if "window_s" in out and "overlap_s" in out:
        w, step = float(out["window_s"]), float(out["window_s"]) - float(out["overlap_s"])
        starts = [0.0]
        while starts[-1] + w < duration:
            starts.append(starts[-1] + step)
        out["step_s"] = step
        out["n_windows"] = len(starts)
        out["windows_example"] = ", ".join(f"{a:g}-{min(duration, a + w):g}" for a in starts[:4])
    if "scan_every_s" in out:  # coarse scan: the window split evenly into sheets of at most 36 frames
        every = float(out["scan_every_s"])
        w = float(out.get("window_s", 35 * every))
        out["scan_sheet_s"] = round(w / math.ceil(w / (35 * every)), 1)
        out["scan_n"] = round(out["scan_sheet_s"] / every) + 1
    if "focus_fps" in out:     # closer look: one sheet of 36 frames
        out["focus_n"] = 36
        out["focus_span_s"] = round(35 / float(out["focus_fps"]), 1)
    return out


def gen_kwargs(env: Environment, max_tokens: int, reasoning_effort: str | None = None,
               temperature: float | None = None, service_tier: str | None = None) -> dict[str, Any]:
    g: dict[str, Any] = {"max_tokens": max_tokens}
    if reasoning_effort:
        g["reasoning_effort"] = reasoning_effort
    if temperature is not None:
        g["temperature"] = temperature
    if service_tier:
        g["service_tier"] = service_tier
    left = env.meter.remaining_wall()
    if left is not None:
        g["timeout"] = max(1.0, left)  # the hard stop also cuts a model call short
    return g


def model_call(env: Environment, provider: str, model: str, messages: list[dict[str, Any]],
               tools: list[dict[str, Any]], turn: int, images_in_context: int, **gen: Any) -> ChatResult | str:
    """One model call, recorded in the meter and the trace. Returns the result, or a stop reason on failure
    (a failed call still counts as model time)."""
    t_call = time.perf_counter()
    try:
        r = chat(provider, model, strip_private(messages), tools=tools, **gen)
    except openai.APITimeoutError:
        dt = time.perf_counter() - t_call
        env.meter.model_s += dt
        env.trace.event("model_error", turn=turn, error="timeout", latency_s=round(dt, 3))
        return "budget_wall" if env.meter.remaining_wall() is not None else "model_error"
    except Exception as e:  # noqa: BLE001 - report any provider failure and end the episode
        dt = time.perf_counter() - t_call
        env.meter.model_s += dt
        env.trace.event("model_error", turn=turn, error=f"{type(e).__name__}: {str(e)[:1000]}",
                        attempts=getattr(e, "attempts", None), latency_s=round(dt, 3))
        return "model_error"
    env.record_model_call(
        cost_usd=r.cost_usd, latency_s=r.latency_s, input_tokens=r.input_tokens,
        output_tokens=r.output_tokens, reasoning_tokens=r.reasoning_tokens, cached_tokens=r.cached_tokens,
        turn=turn, provider=provider, model=model, finish_reason=r.finish_reason, text=r.text,
        reasoning=r.reasoning, tool_calls=r.tool_calls, images_in_context=images_in_context,
        attempts=r.attempts, retry_wait_s=round(r.retry_wait_s, 3))
    return r


def run_tool_calls(env: Environment, tool_calls: list[dict[str, Any]], max_view: int | None = None
                   ) -> tuple[list[dict[str, Any]], list[ToolImage], dict[str, ToolResult]]:
    """Run one turn's tool calls. Returns the tool messages (in call order), the images they produced and
    the results by call id. Calls with bad JSON, or viewing calls beyond max_view, get an error message."""
    calls, early, n_view = [], {}, 0
    for c in tool_calls:
        try:
            args = json.loads(c["arguments"] or "{}")
        except json.JSONDecodeError as e:
            early[c["id"]] = f"Error: arguments are not valid JSON ({e})"
            continue
        if c["name"] in VIEWING and max_view is not None:
            n_view += 1
            if n_view > max_view:
                early[c["id"]] = f"Error: at most {max_view} images per turn; call it again next turn"
                continue
        calls.append((c["name"], args, c["id"]))
    results = dict(zip([c[2] for c in calls], env.call_many(calls))) if calls else {}
    msgs, images = [], []
    for c in tool_calls:
        res = results.get(c["id"])
        msgs.append({"role": "tool", "tool_call_id": c["id"], "content": early[c["id"]] if res is None else res.text})
        if res is not None:
            images += res.images
    return msgs, images, results


def image_parts(images: list[ToolImage]) -> list[dict[str, Any]]:
    """Captioned image parts for a user message (the _ keys are bookkeeping for the memory policy)."""
    parts: list[dict[str, Any]] = []
    for im in images:
        parts.append({"type": "text", "text": f"Image {im.image_id}: {im.caption}"})
        parts.append({"type": "image_url", "image_url": {"url": F.to_data_url(im.image)},
                      "_image_id": im.image_id, "_caption": im.caption})
    return parts


class LLMPolicy:
    name = "llm"

    def __init__(self, cfg: LLMConfig) -> None:
        self.cfg = cfg
        self.max_images = min(cfg.max_images, provider_max_images(cfg.provider, cfg.model))
        self.memory = ImageMemory(self.max_images, cfg.drop_batch)

    def run(self, env: Environment) -> str:
        cfg = self.cfg
        system = build_system_prompt(env, cfg.prompt, self.max_images, **prompt_values(env.duration, cfg.prompt_vars))
        env.trace.event("prompt", system=system, llm_config=cfg.to_dict(), max_images=self.max_images)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": "Begin. The draft log is empty.\n\n" + env.state_text()},
        ]
        idle, turn = 0, 0
        while True:
            reason = env.check_budget()
            if reason:
                return reason
            turn += 1
            gen = gen_kwargs(env, cfg.max_tokens, cfg.reasoning_effort, cfg.temperature, cfg.service_tier)
            r = model_call(env, cfg.provider, cfg.model, messages, env.tool_specs(), turn,
                           self.memory.count(messages), **gen)
            if isinstance(r, str):
                return r
            messages.append(r.message)

            if not r.tool_calls:
                idle += 1
                if cfg.stop_after_idle_turns is not None and idle >= cfg.stop_after_idle_turns:
                    return "idle"
                messages.append({"role": "user", "content": "You didn't call a tool. Keep working with the tools, "
                                 "or call finish if the log is complete.\n\n" + env.state_text()})
                continue
            idle = 0

            tool_msgs, images, results = run_tool_calls(env, r.tool_calls, max_view=self.max_images)
            messages += tool_msgs
            messages.append({"role": "user", "content": image_parts(images) + [{"type": "text",
                                                                               "text": env.state_text()}]})
            dropped = self.memory.apply(messages)
            if dropped:
                env.trace.event("memory", dropped=dropped, kept=self.memory.count(messages))
            if any(res.finish for res in results.values()):
                return "finished"
