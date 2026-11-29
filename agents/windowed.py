"""Windowed agent: the matched video-vs-contact-sheet experiment (docs: "Video vs. contact sheets" plan).

    policy = WindowedPolicy(provider="fireworks", model="accounts/fireworks/models/glm-5p3-flash",
                            modality="video", window_s=60, fps=2, bucket=..., aws_profile=...)

The harness, not the agent, shows the session in order, one window at a time (windows of `window_s` with
`overlap_frac` overlap). Both arms see the same frames: decoded once at `fps`, resized to `frame_long_side`,
with the time printed on each. The only difference between the arms is how a window is shown:

    modality="video"   the frames encoded as one clip (H.264 at `fps`), sent as a video_url (Fireworks takes
                       video only by URL: the clip goes to a private S3 bucket behind a pre-signed URL and is
                       deleted when the window is done)
    modality="sheets"  the frames tiled into contact sheets of `sheet_frames` (`sheet_cols` columns); tiles are
                       `sheet_tile` px on the long side (default `frame_long_side`; smaller = token-matched arm)

Each window is a short conversation with the same tools in both arms: the logging tools, `next_window`, and
(with `vision_tools`) contact_sheet / zoom / view_frame for closer looks. The window ends when the agent calls
next_window, answers without a tool call, or uses `max_turns_per_window` turns. Earlier windows are not shown
again; the draft log and notes carry over (they are in the state block of every turn).
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from agents.env import frames as F
from agents.env.environment import Environment
from agents.env.llm_policy import (
    build_system_prompt,
    gen_kwargs,
    image_parts,
    model_call,
    run_tool_calls,
)
from agents.env.tools import VIEWING, openai_tools
from agents.providers import max_images as provider_max_images

_TRANSIENT = re.compile(r"Error code: (5\d\d|429)\b|APIConnectionError|InternalServerError|RateLimitError")


def _transient(event: dict[str, Any]) -> bool:
    """A failed model call worth sending again after a wait (server error, rate limit, dropped connection)."""
    return event.get("kind") == "model_error" and bool(_TRANSIENT.search(str(event.get("error", ""))))


LOG_TOOLS = ("add_set", "update_set", "delete_set", "update_notes", "next_window")
VISION_STEP = (" Where you are unsure whether something is a set, or where it starts or ends, look closer with "
               "a denser contact sheet first; tool calls in one turn run at the same time.")


@dataclass
class WindowedPolicy:
    provider: str
    model: str
    modality: str = "video"            # video | sheets
    window_s: float = 60.0
    overlap_frac: float = 0.2
    fps: float = 2.0
    frame_long_side: int = 320
    sheet_tile: int | None = None      # sheets arm: tile long side (None = frame_long_side)
    sheet_frames: int = 30
    sheet_cols: int = 6
    vision_tools: bool = True
    max_turns_per_window: int = 4
    max_failed_windows: int = 3        # consecutive windows whose model call failed before the episode stops
    max_view_per_turn: int = 6         # closer-look images per turn
    outage_waits_s: tuple[float, ...] = (30, 60, 120, 240, 480)  # waits before resending a call that hit a 5xx/429
    call_timeout_s: float = 600.0      # a call still unanswered after this is a provider stall (calls take < 60 s)
    max_tokens: int = 8000
    reasoning_effort: str | None = "low"
    temperature: float | None = None
    crf: int = 23
    bucket: str | None = None          # video arm only
    aws_profile: str | None = None
    prefix: str = "glm-video/windowed"   # the upload permission covers glm-video/ only
    url_expiry_s: int = 3600
    prompt: str = "system_final.md"
    how_to_work: str = "how_to_work_windowed.md"

    name = "windowed"

    def __post_init__(self) -> None:
        if self.modality not in ("video", "sheets"):
            raise ValueError("modality must be 'video' or 'sheets'")
        if self.modality == "video" and not (self.bucket and self.aws_profile):
            raise ValueError("the video arm needs bucket and aws_profile")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def overlap_s(self) -> float:
        return round(self.window_s * self.overlap_frac, 3)

    @property
    def tool_names(self) -> tuple[str, ...]:
        return LOG_TOOLS + (VIEWING if self.vision_tools else ())

    def windows(self, duration: float) -> list[tuple[float, float]]:
        step = self.window_s - self.overlap_s
        out, a = [], 0.0
        while True:
            b = min(duration, a + self.window_s)
            out.append((a, b))
            if b >= duration - 1e-6:
                return out
            a += step

    # ---- showing a window -----------------------------------------------------------------------

    def frame_times(self, a: float, b: float) -> list[float]:
        n = max(1, round((b - a) * self.fps))
        return [round(a + i / self.fps, 3) for i in range(n)]

    def _frames(self, env: Environment, times: list[float], side: int) -> list:
        """The window's frames: decoded at frame_long_side (disk-cached, F.window_frame), resized to `side` for
        a smaller tile, then labeled with their time."""
        ims = F.window_frames(env.session_id, times, self.frame_long_side)
        return [F.label(F.resize_long_side(im, side), f"{t:.1f}s") for im, t in zip(ims, times)]

    def _aws(self, *args: str) -> str:
        return subprocess.run(["aws", "--profile", str(self.aws_profile), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def _video(self, env: Environment, ims: list, key: str, tmp: Path) -> tuple[str, int]:
        d = tmp / Path(key).stem
        d.mkdir()
        for i, im in enumerate(ims):
            im.save(d / f"{i:05d}.png")
        out = d / "clip.mp4"
        cmd = ["ffmpeg", "-v", "error", "-y", "-framerate", f"{self.fps:g}", "-i", str(d / "%05d.png"),
               "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-crf", str(self.crf), "-preset", "veryfast", str(out)]
        with F.FFMPEG_SLOTS:
            subprocess.run(cmd, check=True, capture_output=True)
        self._aws("s3", "cp", str(out), f"s3://{self.bucket}/{key}", "--only-show-errors")
        url = self._aws("s3", "presign", f"s3://{self.bucket}/{key}", "--expires-in", str(self.url_expiry_s))
        return url, out.stat().st_size

    def present(self, env: Environment, a: float, b: float, key: str, tmp: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The window as message parts, and what was shown (for the trace)."""
        times = self.frame_times(a, b)
        if self.modality == "video":
            ims = self._frames(env, times, self.frame_long_side)
            url, size = self._video(env, ims, key, tmp)
            w, h = ims[0].size
            parts = [{"type": "text", "text": f"Video clip {a:.1f}-{b:.1f}s: {len(times)} frames at {self.fps:g} fps "
                                              f"({w}x{h}), the time printed on every frame."},
                     {"type": "video_url", "video_url": {"url": url}}]
            return parts, {"n_frames": len(times), "frame_size": [w, h], "clip_bytes": size, "key": key}
        side = self.sheet_tile or self.frame_long_side
        ims = self._frames(env, times, side)
        images = []
        for i in range(0, len(ims), self.sheet_frames):
            chunk, ts = ims[i:i + self.sheet_frames], times[i:i + self.sheet_frames]
            sheet = F.tile(chunk, self.sheet_cols)
            images.append(env.new_image("sheet", sheet, f"contact sheet {ts[0]:.1f}-{ts[-1]:.1f}s, {len(ts)} frames "
                                                        f"at {self.fps:g} fps ({sheet.size[0]}x{sheet.size[1]})", ts))
        w, h = ims[0].size
        return image_parts(images), {"n_frames": len(times), "frame_size": [w, h], "n_sheets": len(images),
                                     "images": [im.image_id for im in images]}

    # ---- the episode ----------------------------------------------------------------------------

    def run(self, env: Environment) -> str:
        view = ("as a video clip" if self.modality == "video"
                else f"as contact sheets of up to {self.sheet_frames} frames each")
        system = build_system_prompt(env, self.prompt, 0, how_to_work=self.how_to_work, window_s=self.window_s,
                                     overlap_s=self.overlap_s, window_view=view, fps=self.fps,
                                     vision_step=VISION_STEP if self.vision_tools else "")
        env.trace.event("prompt", system=system, policy_config=self.to_dict())
        missing = [t for t in self.tool_names if t not in env.tools]
        if missing:
            raise ValueError(f"the config's tools list lacks {missing}")
        specs = openai_tools(self.tool_names)
        wins = self.windows(env.viewable_until)
        run_tag = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        keys = [f"{self.prefix}/{run_tag}/{env.session_id}/{i:04d}_{a:07.1f}.mp4" for i, (a, _) in enumerate(wins)]
        uploaded: list[str] = []
        failed = 0
        try:
            with tempfile.TemporaryDirectory() as td:
                for i, (a, b) in enumerate(wins, start=1):
                    reason = env.check_budget()
                    if reason:
                        return reason
                    t0 = time.perf_counter()
                    parts, shown = self.present(env, a, b, keys[i - 1], Path(td))
                    prep_s = time.perf_counter() - t0
                    env.meter.charge_tools(prep_s)
                    if self.modality == "video":
                        uploaded.append(keys[i - 1])
                    env.trace.event("window", index=i, n_windows=len(wins), start=a, end=b, modality=self.modality,
                                    fps=self.fps, prep_s=round(prep_s, 3), **shown)
                    reason = self._window(env, system, specs, i, len(wins), a, b, parts)
                    failed = failed + 1 if reason == "window_failed" else 0
                    if reason == "window_failed":
                        reason = "model_error" if failed >= self.max_failed_windows else None
                    if self.modality == "video":
                        self._delete(env, [keys[i - 1]])
                        uploaded.remove(keys[i - 1])
                    if reason:
                        return reason
        finally:
            if uploaded:
                self._delete(env, uploaded)
        return "finished"

    def _window(self, env: Environment, system: str, specs: list[dict[str, Any]], i: int, n: int,
                a: float, b: float, parts: list[dict[str, Any]]) -> str | None:
        """One window's conversation. Returns a stop reason for the episode, or None to go on."""
        head = f"Window {i} of {n}: {a:.1f}-{b:.1f}s."
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": parts + [{"type": "text", "text": f"{head}\n\n{env.state_text()}"}]}]
        for turn in range(1, self.max_turns_per_window + 1):
            reason = env.check_budget()
            if reason:
                return reason
            n_media = sum(1 for m in messages if isinstance(m.get("content"), list)
                          for p in m["content"] if p.get("type") in ("image_url", "video_url"))
            for wait in (*self.outage_waits_s, None):
                gen = gen_kwargs(env, self.max_tokens, self.reasoning_effort, self.temperature)
                capped = gen.get("timeout", float("inf")) > self.call_timeout_s
                if capped:
                    gen["timeout"] = self.call_timeout_s
                r = model_call(env, self.provider, self.model, messages, specs, f"{i}.{turn}",  # type: ignore[arg-type]
                               n_media, **gen)
                last = env.trace.events[-1]
                stalled = capped and last.get("kind") == "model_error" and last.get("error") == "timeout"
                if stalled and wait is not None:
                    # The provider never answered: like an outage, the stalled time is not the agent's.
                    dt = float(last.get("latency_s", 0.0))
                    env.meter.started += dt
                    env.meter.model_s -= dt
                    env.trace.event("outage_wait", turn=f"{i}.{turn}", wait_s=0, stalled_s=dt)
                    continue
                if stalled:
                    r = "model_error"  # stalled on every try: the window fails, the episode goes on
                if r != "model_error" or wait is None or not _transient(last):
                    break
                # A provider outage: wait and send the same call again. The wait is not the agent's time, so it
                # is taken off the wall clock (and recorded).
                env.trace.event("outage_wait", turn=f"{i}.{turn}", wait_s=wait)
                time.sleep(wait)
                env.meter.started += wait
            if isinstance(r, str):
                return r if r == "budget_wall" else "window_failed"  # one failed window doesn't end the episode
            messages.append(r.message)
            if not r.tool_calls:
                return None
            # closer looks per turn: at most max_view_per_turn, and never past the provider's images per request
            room = provider_max_images(self.provider, self.model) - n_media
            tool_msgs, images, _ = run_tool_calls(env, r.tool_calls, max_view=max(0, min(self.max_view_per_turn, room)))
            messages += tool_msgs
            if any(c["name"] == "next_window" for c in r.tool_calls):
                return None
            left = self.max_turns_per_window - turn
            if not left:
                return None
            note = (f"{head} {left} turn{'s' if left > 1 else ''} left in this window"
                    + ("; log what you have and call next_window." if left == 1 else "."))
            messages.append({"role": "user", "content": image_parts(images)
                             + [{"type": "text", "text": f"{note}\n\n{env.state_text()}"}]})
        return None

    def _delete(self, env: Environment, keys: list[str]) -> None:
        failed = []
        for k in keys:
            try:
                self._aws("s3", "rm", f"s3://{self.bucket}/{k}", "--only-show-errors")
            except subprocess.CalledProcessError:
                failed.append(k)
        env.trace.event("clips_deleted", n=len(keys) - len(failed), failed=failed)
