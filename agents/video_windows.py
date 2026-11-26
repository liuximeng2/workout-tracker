"""Video-window policy: the model watches the session as short video clips instead of images (experiment).

    policy = VideoWindowPolicy(bucket="ai-agents-workout-tracker", aws_profile="workout-video")

The session is cut into windows of `window_s` seconds that start every `window_s - overlap_s` seconds. Each
window becomes a small clip (proxy, letterbox cropped, `height` px, `fps`, no audio), is uploaded to a private
S3 bucket and sent to the model as a `video_url` with a pre-signed URL that expires after `url_expiry_s`.
Fireworks serverless accepts video only by URL (base64 data URLs are rejected), and GLM 5.3 Flash reads
video well in plain text but rarely logs through tool calls, so the model answers with JSON and the policy
writes the sets into the draft with add_set. Sets from overlapping windows that overlap in time are merged.
Every uploaded clip is deleted at the end of the episode.

Weight and reps are left null (not the priority; video rep counts were unreliable in the smoke test).
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock
from typing import Any

from agents.env import Environment
from agents.env import frames as F
from agents.env.draft import EQUIPMENT
from agents.env.llm_policy import build_system_prompt, gen_kwargs
from agents.providers import chat


@dataclass
class VideoWindowPolicy:
    bucket: str
    aws_profile: str
    provider: str = "fireworks"
    model: str = "accounts/fireworks/models/glm-5p3-flash"
    window_s: float = 60.0
    overlap_s: float = 15.0
    height: int = 360
    fps: float = 2.0
    crf: int = 30
    parallel: int = 4                 # windows processed at once
    min_set_s: float = 3.0
    max_tokens: int = 8000
    reasoning_effort: str | None = "low"
    temperature: float | None = None
    url_expiry_s: int = 3600
    prefix: str = "glm-video"
    prompt: str = "video_window_v1.md"

    name = "video_windows"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    # ---- windows and clips --------------------------------------------------------------------

    def windows(self, duration: float) -> list[tuple[float, float]]:
        step = self.window_s - self.overlap_s
        out, a = [], 0.0
        while True:
            b = min(duration, a + self.window_s)
            out.append((a, b))
            if b >= duration:
                return out
            a += step

    def _aws(self, *args: str) -> str:
        return subprocess.run(["aws", "--profile", self.aws_profile, *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def _clip(self, sid: str, a: float, b: float, path: Path) -> None:
        l, t, r, btm = F.content_box(sid, a)
        vf = f"crop={r - l}:{btm - t}:{l}:{t},scale=-2:{self.height},fps={self.fps:g}"
        cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}",
               "-i", str(F.session_video(sid).proxy), "-vf", vf, "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-crf", str(self.crf), "-preset", "veryfast", str(path)]
        with F.FFMPEG_SLOTS:
            subprocess.run(cmd, check=True, capture_output=True)

    # ---- one window -----------------------------------------------------------------------------

    def _window(self, env: Environment, system: str, a: float, b: float, key: str, tmp: Path,
                lock: Lock, idx: int) -> list[dict[str, Any]]:
        t0 = time.perf_counter()
        path = tmp / f"{idx:04d}.mp4"
        self._clip(env.session_id, a, b, path)
        self._aws("s3", "cp", str(path), f"s3://{self.bucket}/{key}", "--only-show-errors")
        url = self._aws("s3", "presign", f"s3://{self.bucket}/{key}", "--expires-in", str(self.url_expiry_s))
        prep_s = time.perf_counter() - t0
        with lock:
            env.meter.charge_tools(prep_s)
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": [
                        {"type": "video_url", "video_url": {"url": url}},
                        {"type": "text", "text": f"This clip is {b - a:.1f} s long. List the camera wearer's "
                                                 "sets in it as JSON."}]}]
        gen = gen_kwargs(env, self.max_tokens, self.reasoning_effort, self.temperature)
        t1 = time.perf_counter()
        try:
            r = chat(self.provider, self.model, messages, **gen)
        except Exception as e:  # noqa: BLE001 - one failed window shouldn't end the episode
            with lock:
                env.meter.model_s += time.perf_counter() - t1
                env.trace.event("model_error", turn=idx, window=[a, b],
                                error=f"{type(e).__name__}: {str(e)[:500]}", attempts=getattr(e, "attempts", None))
            return []
        sets, err = parse_sets(r.text, b - a)
        with lock:
            env.record_model_call(
                cost_usd=r.cost_usd, latency_s=r.latency_s, input_tokens=r.input_tokens,
                output_tokens=r.output_tokens, reasoning_tokens=r.reasoning_tokens, cached_tokens=r.cached_tokens,
                turn=idx, provider=self.provider, model=self.model, finish_reason=r.finish_reason, text=r.text,
                reasoning=r.reasoning, tool_calls=[], images_in_context=0, attempts=r.attempts,
                retry_wait_s=round(r.retry_wait_s, 3), window=[a, b], prep_s=round(prep_s, 3))
            env.trace.event("video_window", turn=idx, window=[a, b], key=key, sets=sets, parse_error=err)
        return [{**s, "start": s["start"] + a, "end": s["end"] + a} for s in sets]

    # ---- the episode ----------------------------------------------------------------------------

    def run(self, env: Environment) -> str:
        system = build_system_prompt(env, self.prompt, 0)
        env.trace.event("prompt", system=system, policy_config=self.to_dict())
        wins = self.windows(env.viewable_until)
        run_tag = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        keys = [f"{self.prefix}/{run_tag}/{env.session_id}/{i:04d}_{a:07.1f}.mp4" for i, (a, _) in enumerate(wins)]
        lock, found, reason = Lock(), [], "plan_done"
        try:
            with tempfile.TemporaryDirectory() as td, ThreadPoolExecutor(max_workers=self.parallel) as pool:
                for start in range(0, len(wins), self.parallel):
                    reason_now = env.check_budget()
                    if reason_now:
                        reason = reason_now
                        break
                    batch = range(start, min(len(wins), start + self.parallel))
                    futs = [pool.submit(self._window, env, system, *wins[i], keys[i], Path(td), lock, i + 1)
                            for i in batch]
                    for f in futs:
                        found += f.result()
        finally:
            self._delete(env, keys)
        self._log(env, merge_sets(found, self.min_set_s))
        return reason

    def _delete(self, env: Environment, keys: list[str]) -> None:
        failed = []
        for k in keys:
            try:
                self._aws("s3", "rm", f"s3://{self.bucket}/{k}", "--only-show-errors")
            except subprocess.CalledProcessError:
                failed.append(k)
        env.trace.event("clips_deleted", n=len(keys) - len(failed), failed=failed)

    def _log(self, env: Environment, sets: list[dict[str, Any]]) -> None:
        for s in sets:
            ex = s.get("exercise") if s.get("exercise") in env.vocabulary else None
            eq = s.get("equipment") if s.get("equipment") in EQUIPMENT else None
            env.call("add_set", {"start": round(s["start"], 2), "end": round(s["end"], 2), "exercise": ex,
                                 "equipment": eq, "weight_lb": None, "per_side_lb": None, "reps": None})


def parse_sets(text: str | None, clip_s: float) -> tuple[list[dict[str, Any]], str | None]:
    """Sets from the model's JSON answer, clamped to the clip. Returns (sets, error or None)."""
    if not text or "{" not in text:
        return [], "no JSON in the answer"
    m = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        doc = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError as e:
        return [], f"bad JSON: {e}"
    out = []
    for s in doc.get("sets") or []:
        try:
            a, b = max(0.0, float(s["start"])), min(clip_s, float(s["end"]))
        except (KeyError, TypeError, ValueError):
            continue
        if b > a:
            out.append({"start": a, "end": b, "exercise": s.get("exercise"), "equipment": s.get("equipment")})
    return out, None


def merge_sets(sets: list[dict[str, Any]], min_set_s: float) -> list[dict[str, Any]]:
    """Merge sets that overlap in time (the same set seen in two overlapping windows): the union of their
    ranges, with the exercise and equipment of the longest one. Drops sets shorter than min_set_s."""
    out: list[dict[str, Any]] = []
    for s in sorted(sets, key=lambda s: s["start"]):
        if out and s["start"] < out[-1]["end"]:
            cur = out[-1]
            longest = cur if cur["_len"] >= s["end"] - s["start"] else s
            cur.update(start=min(cur["start"], s["start"]), end=max(cur["end"], s["end"]),
                       exercise=longest["exercise"], equipment=longest["equipment"],
                       _len=max(cur["_len"], s["end"] - s["start"]))
        else:
            out.append({**s, "_len": s["end"] - s["start"]})
    return [{k: v for k, v in s.items() if k != "_len"} for s in out if s["end"] - s["start"] >= min_set_s]
