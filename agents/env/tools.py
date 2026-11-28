"""The agent's tools: JSON-schema specs (OpenAI function-calling format), caps and implementations.

Viewing tools return images; log and notes tools change the draft. All times are seconds on the session
timeline. Every image is labeled with the time it shows (e.g. "183.4s"), in the same unit the tools use.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from PIL import Image

from . import frames as F
from .draft import EQUIPMENT, ToolError

if TYPE_CHECKING:
    from .environment import Environment

CAPS = {
    "frame_long_side": (160, 960),
    "sheet_tiles": (2, 36),
    "sheet_cols": (1, 8),
    "tile_long_side": (96, 480),
    "sheet_long_side_max": 2048,
    "zoom_long_side": (160, 1024),
    "zoom_min_box": 0.05,
    "notes_chars": 4000,
}

VIEWING = ("view_frame", "contact_sheet", "zoom")
LOGGING = ("add_set", "update_set", "delete_set", "label_range", "update_notes", "finish")
ALL_TOOLS = VIEWING + LOGGING


@dataclass
class ToolImage:
    image_id: str
    kind: str
    image: Image.Image
    caption: str                 # shown to the model next to the image, and kept when the image is dropped
    times: list[float]           # session times the image shows


@dataclass
class ToolResult:
    text: str
    images: list[ToolImage] = field(default_factory=list)
    error: bool = False
    finish: bool = False


def _sec(t: float) -> str:
    return f"{t:.1f}s"


# ---- specs ------------------------------------------------------------------------------------

_num = {"type": "number"}
_nullable_num = {"type": ["number", "null"]}

SPECS: dict[str, dict[str, Any]] = {
    "view_frame": {
        "description": "Show one video frame at time t (seconds). long_side sets the image size in pixels "
                       f"({CAPS['frame_long_side'][0]}-{CAPS['frame_long_side'][1]}); larger shows more detail "
                       "but costs more tokens.",
        "parameters": {"type": "object", "properties": {
            "t": {**_num, "description": "time in seconds"},
            "long_side": {"type": "integer", "description": "longer image side in pixels", "default": 480}},
            "required": ["t"]},
    },
    "contact_sheet": {
        "description": "Show n_frames evenly spaced frames from t_start to t_end (both included) tiled into one "
                       "image, row by row, each labeled with its time. The cheapest way to see a long stretch. "
                       f"n_frames {CAPS['sheet_tiles'][0]}-{CAPS['sheet_tiles'][1]}, cols {CAPS['sheet_cols'][0]}-"
                       f"{CAPS['sheet_cols'][1]}, tile_long_side {CAPS['tile_long_side'][0]}-{CAPS['tile_long_side'][1]} px; "
                       f"the whole sheet must stay within {CAPS['sheet_long_side_max']} px.",
        "parameters": {"type": "object", "properties": {
            "t_start": _num, "t_end": _num,
            "n_frames": {"type": "integer", "default": 16},
            "cols": {"type": "integer", "default": 4},
            "tile_long_side": {"type": "integer", "default": 320}},
            "required": ["t_start", "t_end"]},
    },
    "zoom": {
        "description": "Show a crop of the full-resolution original video at time t, e.g. to read plates, a "
                       "dumbbell label, a weight stack pin or a machine display. box = [x0, y0, x1, y1] as "
                       "fractions of the frame width/height (0-1, origin top-left). long_side "
                       f"{CAPS['zoom_long_side'][0]}-{CAPS['zoom_long_side'][1]} px.",
        "parameters": {"type": "object", "properties": {
            "t": _num,
            "box": {"type": "array", "items": _num, "minItems": 4, "maxItems": 4},
            "long_side": {"type": "integer", "default": 768}},
            "required": ["t", "box"]},
    },
    "add_set": {
        "description": "Record a set: paints start-end as exercising and creates a set entry; returns its set_id. "
                       "Use null for anything the video doesn't show (abstaining is better than guessing). "
                       "Weight in lb: per_side_lb for bar-loaded equipment (plates on ONE side, without the bar), "
                       "otherwise weight_lb (one dumbbell; the stack/pin or display value for machines and cables).",
        "parameters": {"type": "object", "properties": {
            "start": _num, "end": _num,
            "exercise": {"type": ["string", "null"], "description": "exact name from the exercise vocabulary, or null"},
            "equipment": {"type": ["string", "null"], "enum": [*EQUIPMENT, None]},
            "weight_lb": _nullable_num, "per_side_lb": _nullable_num,
            "reps": {"type": ["integer", "null"], "description": "full reps only, or null"}},
            "required": ["start", "end"]},
    },
    "update_set": {
        "description": "Change fields of an existing set (only the fields you pass), including its start/end.",
        "parameters": {"type": "object", "properties": {
            "set_id": {"type": "string"}, "start": _num, "end": _num,
            "exercise": {"type": ["string", "null"]}, "equipment": {"type": ["string", "null"], "enum": [*EQUIPMENT, None]},
            "weight_lb": _nullable_num, "per_side_lb": _nullable_num, "reps": {"type": ["integer", "null"]}},
            "required": ["set_id"]},
    },
    "delete_set": {
        "description": "Delete a set; its time range becomes rest.",
        "parameters": {"type": "object", "properties": {"set_id": {"type": "string"}}, "required": ["set_id"]},
    },
    "label_range": {
        "description": "Label start-end as 'setup' (handling equipment to prepare a set: loading plates, picking "
                       "up dumbbells, adjusting a machine) or 'rest' (everything else). Can't cover a set.",
        "parameters": {"type": "object", "properties": {
            "start": _num, "end": _num, "label": {"type": "string", "enum": ["setup", "rest"]}},
            "required": ["start", "end", "label"]},
    },
    "update_notes": {
        "description": f"Replace your notepad (max {CAPS['notes_chars']} characters). Old images are removed from "
                       "the conversation over time, so keep anything you will need here or in the draft log.",
        "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
    "finish": {
        "description": "End the episode; the current draft log is your final answer.",
        "parameters": {"type": "object", "properties": {}},
    },
    "next_window": {
        "description": "You are done with the current window: move on to the next one. On the last window this "
                       "ends the episode, and the draft log is your final answer.",
        "parameters": {"type": "object", "properties": {}},
    },
}


def openai_tools(names: tuple[str, ...] | list[str]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": n, **SPECS[n]}} for n in names]


# ---- helpers ----------------------------------------------------------------------------------

def _int(args: dict[str, Any], name: str, default: int, cap: tuple[int, int]) -> int:
    v = args.get(name, default)
    if v is None:
        v = default
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, bool) or not isinstance(v, int):
        raise ToolError(f"{name} must be an integer")
    if not cap[0] <= v <= cap[1]:
        raise ToolError(f"{name} must be between {cap[0]} and {cap[1]}")
    return v


def _time(env: Environment, args: dict[str, Any], name: str) -> float:
    v = args.get(name)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ToolError(f"{name} must be a number (seconds)")
    if not -0.01 <= v <= env.duration + 0.01:
        raise ToolError(f"{name} must be within 0-{env.duration:.1f}s")
    return float(min(max(v, 0.0), env.viewable_until))


# ---- implementations --------------------------------------------------------------------------

def view_frame(env: Environment, args: dict[str, Any]) -> ToolResult:
    t = _time(env, args, "t")
    side = _int(args, "long_side", 480, CAPS["frame_long_side"])
    img = F.label(F.resize_long_side(F.proxy_frame(env.session_id, t), side), _sec(t))
    im = env.new_image("frame", img, f"frame at {_sec(t)} ({img.size[0]}x{img.size[1]})", [t])
    return ToolResult(f"Image {im.image_id}: {im.caption}", [im])


def contact_sheet(env: Environment, args: dict[str, Any]) -> ToolResult:
    a, b = _time(env, args, "t_start"), _time(env, args, "t_end")
    if not b > a:
        raise ToolError("t_end must be after t_start")
    n = _int(args, "n_frames", 16, CAPS["sheet_tiles"])
    cols = _int(args, "cols", 4, CAPS["sheet_cols"])
    side = _int(args, "tile_long_side", 320, CAPS["tile_long_side"])
    w0, h0 = env.frame_size
    tw, th = (side, round(side * h0 / w0)) if w0 >= h0 else (round(side * w0 / h0), side)
    rows = -(-n // cols)
    sw, sh = cols * tw + (cols - 1) * 4, rows * th + (rows - 1) * 4
    if max(sw, sh) > CAPS["sheet_long_side_max"]:
        raise ToolError(f"sheet would be {sw}x{sh} px; keep it within {CAPS['sheet_long_side_max']} px "
                        "(fewer frames, more/less columns, or smaller tiles)")
    times = [a + i * (b - a) / (n - 1) for i in range(n)]
    img = F.tile([F.label(F.resize_long_side(f, side), _sec(t))
                  for f, t in zip(F.proxy_frames(env.session_id, times), times)], cols)
    step = (b - a) / (n - 1)
    im = env.new_image("sheet", img, f"contact sheet {_sec(a)}-{_sec(b)}, {n} frames every {step:.1f}s, "
                                     f"{cols} columns ({img.size[0]}x{img.size[1]})", times)
    return ToolResult(f"Image {im.image_id}: {im.caption}", [im])


def zoom(env: Environment, args: dict[str, Any]) -> ToolResult:
    t = _time(env, args, "t")
    box = args.get("box")
    if not (isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)):
        raise ToolError("box must be [x0, y0, x1, y1] with fractions 0-1")
    x0, y0, x1, y1 = (float(v) for v in box)
    m = CAPS["zoom_min_box"]
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1) or x1 - x0 < m or y1 - y0 < m:
        raise ToolError(f"box must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1, each side at least {m}")
    side = _int(args, "long_side", 768, CAPS["zoom_long_side"])
    src = F.source_frame(env.session_id, t)
    W, H = src.size
    crop = src.crop((round(x0 * W), round(y0 * H), round(x1 * W), round(y1 * H)))
    img = F.label(F.resize_long_side(crop, side), f"{_sec(t)} zoom")
    im = env.new_image("zoom", img, f"zoom at {_sec(t)} box [{x0:.2f}, {y0:.2f}, {x1:.2f}, {y1:.2f}] "
                                    f"({img.size[0]}x{img.size[1]})", [t])
    return ToolResult(f"Image {im.image_id}: {im.caption}", [im])


_SET_FIELDS = ("exercise", "equipment", "weight_lb", "per_side_lb", "reps")


def add_set(env: Environment, args: dict[str, Any]) -> ToolResult:
    entry = env.draft.add_set(args.get("start"), args.get("end"),
                              **{k: args[k] for k in _SET_FIELDS if k in args})
    return ToolResult(f"Added {entry.describe()}")


def update_set(env: Environment, args: dict[str, Any]) -> ToolResult:
    sid = args.get("set_id")
    entry = env.draft.update_set(sid, **{k: args[k] for k in (*_SET_FIELDS, "start", "end") if k in args})
    return ToolResult(f"Updated {entry.describe()}")


def delete_set(env: Environment, args: dict[str, Any]) -> ToolResult:
    env.draft.delete_set(args.get("set_id"))
    return ToolResult(f"Deleted {args.get('set_id')}")


def label_range(env: Environment, args: dict[str, Any]) -> ToolResult:
    env.draft.label_range(args.get("start"), args.get("end"), args.get("label"))
    return ToolResult(f"Labeled {args.get('start')}-{args.get('end')}s as {args.get('label')}")


def update_notes(env: Environment, args: dict[str, Any]) -> ToolResult:
    text = args.get("text")
    if not isinstance(text, str):
        raise ToolError("text must be a string")
    if len(text) > CAPS["notes_chars"]:
        raise ToolError(f"notes are limited to {CAPS['notes_chars']} characters (got {len(text)})")
    env.notes = text
    return ToolResult(f"Notes updated ({len(text)} characters)")


def finish(env: Environment, args: dict[str, Any]) -> ToolResult:
    return ToolResult("Episode finished; the current draft log is the final answer.", finish=True)


def next_window(env: Environment, args: dict[str, Any]) -> ToolResult:
    return ToolResult("Moving on to the next window.")  # the windowed policy acts on the call itself


IMPLEMENTATIONS: dict[str, Callable[[Environment, dict[str, Any]], ToolResult]] = {
    "view_frame": view_frame, "contact_sheet": contact_sheet, "zoom": zoom,
    "add_set": add_set, "update_set": update_set, "delete_set": delete_set,
    "label_range": label_range, "update_notes": update_notes, "finish": finish, "next_window": next_window,
}
