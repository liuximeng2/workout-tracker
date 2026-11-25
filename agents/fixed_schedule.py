"""Fixed-schedule baseline (PROJECT.md §6.3): no viewing decisions. The policy shows the model contact
sheets of the whole session at a fixed rate, and the model writes the log with the logging tools.

    policy = FixedSchedulePolicy(provider="fireworks", model="accounts/fireworks/models/kimi-k3", fps=0.5)

Turn 1: every sheet + the logging tools -> add_set / label_range calls. If some calls fail (overlaps, bad
values), the errors go back to the model for up to `log_turns - 1` more turns. It's the reference point
for the tool agent: same model, same frames budget class, but no strategy.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from agents.env import Environment
from agents.env.llm_policy import build_system_prompt, gen_kwargs, image_parts, model_call, run_tool_calls
from agents.env.tools import CAPS, LOGGING, openai_tools
from agents.providers import max_images as provider_max_images


@dataclass
class FixedSchedulePolicy:
    provider: str
    model: str
    fps: float = 0.5                 # frames per second of session time
    sheet_frames: int = 36           # frames per contact sheet
    cols: int = 6
    tile_long_side: int = 320        # 6 x 6 tiles of 320 px stay within the 2048 px sheet cap
    log_turns: int = 2               # model turns: the first, plus retries while calls fail
    max_tokens: int = 32000
    reasoning_effort: str | None = "low"
    temperature: float | None = None
    service_tier: str | None = None
    prompt: str = "fixed_schedule_v1.md"

    name = "fixed_schedule"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def schedule(self, env: Environment) -> list[tuple[float, float, int]]:
        """(t_start, t_end, n_frames) per sheet: frames every 1/fps s from 0 to the last viewable time."""
        step = 1.0 / self.fps
        n_total = math.floor(env.viewable_until / step) + 1
        sheets, i = [], 0
        while i < n_total:
            n = min(self.sheet_frames, n_total - i)
            if n < CAPS["sheet_tiles"][0]:          # one leftover frame: show it with its predecessor
                sheets[-1] = (sheets[-1][0], (i + n - 1) * step, sheets[-1][2] + n)
                break
            sheets.append((i * step, (i + n - 1) * step, n))
            i += n
        return sheets

    def run(self, env: Environment) -> str:
        sheets = self.schedule(env)
        cap = provider_max_images(self.provider, self.model)
        if len(sheets) > cap:
            raise ValueError(f"{len(sheets)} sheets exceed the {cap}-image limit of {self.provider}/{self.model}; "
                             "lower fps or raise sheet_frames")
        reason = env.check_budget()
        if reason:
            return reason
        results = env.call_many([("contact_sheet", {"t_start": a, "t_end": b, "n_frames": n, "cols": self.cols,
                                                    "tile_long_side": self.tile_long_side}) for a, b, n in sheets])
        bad = [r.text for r in results if r.error]
        if bad:
            raise RuntimeError(f"contact sheet failed: {bad[0]}")
        images = [im for r in results for im in r.images]

        system = build_system_prompt(env, self.prompt, len(images), step_s=1.0 / self.fps, n_sheets=len(sheets),
                                     sheet_frames=self.sheet_frames, cols=self.cols)
        env.trace.event("prompt", system=system, llm_config=self.to_dict(), max_images=len(images))
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": image_parts(images) + [{"type": "text", "text": "Write the log now.\n\n"
                                                                + env.state_text()}]},
        ]
        tools = openai_tools([t for t in LOGGING if t in env.tools])
        for turn in range(1, self.log_turns + 1):
            reason = env.check_budget()
            if reason:
                return reason
            gen = gen_kwargs(env, self.max_tokens, self.reasoning_effort, self.temperature, self.service_tier)
            r = model_call(env, self.provider, self.model, messages, tools, turn, len(images), **gen)
            if isinstance(r, str):
                return r
            messages.append(r.message)
            if not r.tool_calls:
                return "no_tool_calls"
            tool_msgs, _, res = run_tool_calls(env, r.tool_calls)
            messages += tool_msgs
            if any(x.finish for x in res.values()):
                return "finished"
            errors = [m for m in tool_msgs if m["content"].startswith("Error")]
            if not errors:
                return "plan_done"
            messages.append({"role": "user", "content": f"{len(errors)} call(s) failed (see the tool results). "
                             "Fix them, then call finish.\n\n" + env.state_text()})
        return "plan_done"
