"""The environment one episode runs in: one session, its tools, the draft log, notes, budget and trace.

Policies (scripted or LLM) act only through this class, so every system is charged and traced the same way.

    env = Environment("session_01", budget=Budget(usd=1.0), run_dir=Path("runs/x"))
    env.start(config={...})
    results = env.call_many([("contact_sheet", {...}), ("view_frame", {...})])   # run concurrently
    env.record_model_call(...)                                                   # by LLM policies
    reason = env.check_budget()                                                  # hard stop when not None
    log = env.end("finished")                                                    # §5.2 log of the draft
"""

from __future__ import annotations

import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from typing import Any

from PIL import Image

from schema.validate import vocabulary as default_vocabulary

from . import frames as F
from .budget import Budget, Meter
from .draft import DraftLog, ToolError
from .tools import ALL_TOOLS, CAPS, IMPLEMENTATIONS, ToolImage, ToolResult, openai_tools
from .trace import Trace

ENV_VERSION = "0.2.0"  # 0.2.0: optional motion marks on contact sheets


def git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              cwd=F.REPO_ROOT, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


class Environment:
    def __init__(
        self,
        session_id: str,
        budget: Budget | None = None,
        run_dir: Path | None = None,
        tools: tuple[str, ...] | list[str] = ALL_TOOLS,
        vocabulary: frozenset[str] | None = None,
        motion_marks: bool = False,
    ) -> None:
        unknown = [t for t in tools if t not in IMPLEMENTATIONS]
        if unknown:
            raise ValueError(f"unknown tools: {unknown}")
        self.session_id = session_id
        self.duration = F.session_video(session_id).duration_s
        self.viewable_until = F.viewable_until(session_id)
        l, t, r, b = F.content_box(session_id, 0.0)
        self.frame_size = (r - l, b - t)  # picture size of proxy frames (padding removed)
        self.vocabulary = vocabulary if vocabulary is not None else default_vocabulary()
        self.tools = tuple(tools)
        self.motion_marks = motion_marks  # draw camera-motion marks on contact sheets (motion.py)
        self.draft = DraftLog(self.duration, self.vocabulary)
        self.notes = ""
        self.meter = Meter(budget or Budget())
        self.trace = Trace(run_dir, session_id)
        self.finished = False
        self.stop_reason: str | None = None
        self._n_images = 0
        self._lock = Lock()

    # ---- episode lifecycle --------------------------------------------------------------------

    def start(self, config: dict[str, Any] | None = None) -> None:
        self.meter.started = time.perf_counter()
        self.trace.started = self.meter.started
        self.trace.event("episode_start", session_id=self.session_id, env_version=ENV_VERSION,
                         git_commit=git_commit(), duration_s=self.duration, tools=list(self.tools),
                         caps=CAPS, motion_marks=self.motion_marks, budget=self.meter.budget.to_dict(),
                         config=config or {})

    def end(self, reason: str) -> dict[str, Any]:
        self.stop_reason = reason
        log = self.final_log()
        self.trace.event("episode_end", stop_reason=reason, totals=self.meter.totals(),
                         n_images=self._n_images, final_log=log, notes=self.notes)
        return log

    def final_log(self, source: str = "agent") -> dict[str, Any]:
        return self.draft.to_log(self.session_id, source)

    def check_budget(self) -> str | None:
        """The hard stop: a non-None reason means the policy must stop now (the draft is scored as is)."""
        reason = self.meter.exceeded()
        if reason:
            self.trace.event("budget", exceeded=reason, totals=self.meter.totals())
        return reason

    # ---- tools --------------------------------------------------------------------------------

    def tool_specs(self) -> list[dict[str, Any]]:
        return openai_tools(self.tools)

    def new_image(self, kind: str, image: Image.Image, caption: str, times: list[float]) -> ToolImage:
        with self._lock:
            self._n_images += 1
            image_id = f"#{self._n_images}"
        path = self.trace.save_image(f"img{self._n_images:04d}", F.to_jpeg(image))
        im = ToolImage(image_id, kind, image, caption, times)
        im.path = path  # type: ignore[attr-defined]
        return im

    def _run(self, name: str, args: dict[str, Any], call_id: str | None) -> tuple[ToolResult, float]:
        t0 = time.perf_counter()
        if self.finished:
            result = ToolResult("Error: the episode has finished.", error=True)
        elif name not in self.tools:
            result = ToolResult(f"Error: unknown tool {name!r}; available: {', '.join(self.tools)}", error=True)
        elif not isinstance(args, dict):
            result = ToolResult("Error: arguments must be a JSON object", error=True)
        else:
            try:
                result = IMPLEMENTATIONS[name](self, args)
            except ToolError as e:
                result = ToolResult(f"Error: {e}", error=True)
            except Exception as e:  # a bug or a decoding failure: report it, don't crash the episode
                result = ToolResult(f"Error: {type(e).__name__}: {e}", error=True)
        dt = time.perf_counter() - t0
        if result.finish:
            self.finished = True
        self.trace.event(
            "tool_call", call_id=call_id, name=name, args=args, error=result.error, result=result.text,
            duration_s=round(dt, 4),
            images=[{"id": im.image_id, "kind": im.kind, "path": getattr(im, "path", None),
                     "width": im.image.size[0], "height": im.image.size[1], "times": [round(t, 3) for t in im.times]}
                    for im in result.images])
        return result, dt

    def call(self, name: str, args: dict[str, Any], call_id: str | None = None) -> ToolResult:
        result, dt = self._run(name, args, call_id)
        self.meter.charge_tools(dt)
        return result

    def call_many(self, calls: list[tuple[str, dict[str, Any]] | tuple[str, dict[str, Any], str]]) -> list[ToolResult]:
        """Run one turn's tool calls concurrently. The turn costs the time of its slowest call.

        Log/notes tools run after the viewing tools, in the order given, so edits never race each other.
        """
        calls = [(c[0], c[1], c[2] if len(c) > 2 else None) for c in calls]
        results: list[ToolResult | None] = [None] * len(calls)
        t0 = time.perf_counter()
        viewing = [i for i, c in enumerate(calls) if c[0] in ("view_frame", "contact_sheet", "zoom")]
        if viewing:
            with ThreadPoolExecutor(max_workers=min(8, len(viewing))) as pool:
                for i, (res, _) in zip(viewing, pool.map(lambda i: self._run(*calls[i]), viewing)):
                    results[i] = res
        for i, c in enumerate(calls):
            if results[i] is None:
                results[i] = self._run(*c)[0]
        self.meter.charge_tools(time.perf_counter() - t0)
        return results  # type: ignore[return-value]

    # ---- model calls (LLM policies) -----------------------------------------------------------

    def record_model_call(self, *, cost_usd: float | None, latency_s: float, input_tokens: int, output_tokens: int,
                          reasoning_tokens: int | None = None, cached_tokens: int | None = None,
                          **trace_fields: Any) -> None:
        self.meter.charge_model(cost_usd, latency_s, input_tokens, output_tokens, reasoning_tokens, cached_tokens)
        self.trace.event("model_call", cost_usd=cost_usd, latency_s=round(latency_s, 4), input_tokens=input_tokens,
                         output_tokens=output_tokens, reasoning_tokens=reasoning_tokens, cached_tokens=cached_tokens,
                         **trace_fields)

    # ---- what the agent sees each turn --------------------------------------------------------

    def state_text(self) -> str:
        return "\n".join([
            "=== STATE ===",
            self.meter.line(),
            f"Session duration: {self.duration:.1f}s",
            self.draft.table(),
            "Notes:" + ("\n" + self.notes if self.notes else " (empty)"),
        ])
