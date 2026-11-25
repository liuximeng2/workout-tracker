"""Episode trace: one JSON object per line in runs/<run>/traces/<session>.jsonl, images in runs/<run>/images/<session>/.

Event kinds: episode_start, model_call, tool_call, memory, budget, episode_end (docs/harness_plan.md).
Every event carries `t` (seconds since the episode started) and `ts` (UTC wall time).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any


class Trace:
    def __init__(self, run_dir: Path | None, session_id: str) -> None:
        self.session_id = session_id
        self.started = time.perf_counter()
        self.events: list[dict[str, Any]] = []  # kept in memory too (tests, efficiency metrics)
        self._lock = Lock()
        self.path = self.image_dir = None
        if run_dir is not None:
            self.path = Path(run_dir) / "traces" / f"{session_id}.jsonl"
            self.image_dir = Path(run_dir) / "images" / session_id
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.image_dir.mkdir(parents=True, exist_ok=True)
            self.path.write_text("", encoding="utf-8")

    def event(self, kind: str, **data: Any) -> dict[str, Any]:
        ev = {"kind": kind, "t": round(time.perf_counter() - self.started, 4),
              "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), **data}
        with self._lock:
            self.events.append(ev)
            if self.path is not None:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, default=str) + "\n")
        return ev

    def save_image(self, image_id: str, jpeg: bytes) -> str | None:
        if self.image_dir is None:
            return None
        p = self.image_dir / f"{image_id}.jpg"
        p.write_bytes(jpeg)
        return str(p.relative_to(self.image_dir.parent.parent))


def read_trace(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
