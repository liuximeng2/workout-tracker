"""Image-memory policy v1: at most `max_images` images stay in the conversation.

Providers cap images per request, counting earlier turns (Sail 6-20, Fireworks 120). When the conversation
holds more than `max_images`, the oldest images are replaced by a text stub with their caption, several at a
time (down to `max_images - drop_batch`), so the conversation prefix, and the provider's prompt cache,
changes only every few turns. The draft log and notes are shown every turn, so findings survive.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ImageMemory:
    max_images: int
    drop_batch: int = 4

    def __post_init__(self) -> None:
        if self.max_images < 1:
            raise ValueError("max_images must be >= 1")
        self.drop_batch = max(1, min(self.drop_batch, self.max_images))

    @staticmethod
    def _image_parts(messages: list[dict[str, Any]]) -> list[tuple[int, int]]:
        out = []
        for mi, m in enumerate(messages):
            content = m.get("content")
            if isinstance(content, list):
                out += [(mi, pi) for pi, part in enumerate(content) if part.get("type") == "image_url"]
        return out

    def count(self, messages: list[dict[str, Any]]) -> int:
        return len(self._image_parts(messages))

    def apply(self, messages: list[dict[str, Any]]) -> list[str]:
        """Drop the oldest images in place if over the limit; returns the ids of dropped images."""
        parts = self._image_parts(messages)
        if len(parts) <= self.max_images:
            return []
        keep = self.max_images - self.drop_batch if self.max_images > self.drop_batch else self.max_images
        n_drop = len(parts) - max(keep, 0)
        dropped = []
        for mi, pi in parts[:n_drop]:
            part = messages[mi]["content"][pi]
            image_id = part.get("_image_id", "?")
            caption = part.get("_caption", "")
            messages[mi]["content"][pi] = {"type": "text", "text": f"[image {image_id} removed: {caption}]"}
            dropped.append(image_id)
        return dropped


def strip_private(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy of the messages without our bookkeeping keys (leading underscore), for sending to the API."""
    out = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            m = {**m, "content": [{k: v for k, v in part.items() if not k.startswith("_")} for part in content]}
        out.append(m)
    return out
