"""Budget limits and the meter that tracks spend during an episode (hard stop: see docs/harness_plan.md)."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Budget:
    """Any combination of limits; None = unlimited. All None = a free run."""

    usd: float | None = None
    steps: int | None = None     # model calls
    wall_s: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Meter:
    budget: Budget = field(default_factory=Budget)
    started: float = field(default_factory=time.perf_counter)
    usd: float = 0.0
    usd_unknown_calls: int = 0   # model calls whose price isn't known (cost not counted)
    steps: int = 0
    model_s: float = 0.0
    tool_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0

    def elapsed(self) -> float:
        return time.perf_counter() - self.started

    def remaining_wall(self) -> float | None:
        return None if self.budget.wall_s is None else self.budget.wall_s - self.elapsed()

    def exceeded(self) -> str | None:
        b = self.budget
        if b.usd is not None and self.usd >= b.usd:
            return "budget_usd"
        if b.steps is not None and self.steps >= b.steps:
            return "budget_steps"
        if b.wall_s is not None and self.elapsed() >= b.wall_s:
            return "budget_wall"
        return None

    def charge_model(self, cost_usd: float | None, latency_s: float, input_tokens: int, output_tokens: int,
                     reasoning_tokens: int | None = None, cached_tokens: int | None = None) -> None:
        self.steps += 1
        self.model_s += latency_s
        if cost_usd is None:
            self.usd_unknown_calls += 1
        else:
            self.usd += cost_usd
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.reasoning_tokens += reasoning_tokens or 0
        self.cached_tokens += cached_tokens or 0

    def charge_tools(self, seconds: float) -> None:
        self.tool_s += seconds

    def line(self) -> str:
        """One-line budget status for the agent's state block."""
        b = self.budget
        part = lambda used, lim, fmt: fmt.format(used) + ("" if lim is None else " of " + fmt.format(lim))  # noqa: E731
        return (f"Budget used: {part(self.usd, b.usd, '${:.3f}')} · {part(self.steps, b.steps, '{} model calls')} · "
                f"{part(self.elapsed(), b.wall_s, '{:.0f}s')} wall-clock")

    def totals(self) -> dict[str, Any]:
        wall = self.elapsed()
        return {"usd": self.usd, "usd_unknown_calls": self.usd_unknown_calls, "steps": self.steps,
                "wall_s": wall, "model_s": self.model_s, "tool_s": self.tool_s,
                "overhead_s": max(0.0, wall - self.model_s - self.tool_s),
                "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "reasoning_tokens": self.reasoning_tokens, "cached_tokens": self.cached_tokens}
