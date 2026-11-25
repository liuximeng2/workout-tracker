"""Camera-motion marks (agents/env/motion.py): shift sign, tile classification, contact sheets with marks."""

from pathlib import Path

import numpy as np
import pytest

from agents.env import Environment
from agents.env import motion as MO

REPO = Path(__file__).resolve().parent.parent
video = pytest.mark.skipif(not (REPO / "data" / "proxies" / "session_02.mp4").exists(), reason="no videos")


def test_shift_sign_view_moving_down_is_positive_y():
    rng = np.random.default_rng(0)
    base = np.cumsum(np.cumsum(rng.random((140, 120)), 0), 1).astype(np.float32)
    frames = np.stack([base[20:100, 10:90], base[26:106, 10:90], base[26:106, 13:93]])  # down 6, then right 3
    d = MO.shifts(frames)
    assert tuple(d[1]) == (6, 0) and tuple(d[2]) == (0, 3)


def _path(ys, xs=None):
    ys = np.asarray(ys, float)
    xs = np.zeros_like(ys) if xs is None else np.asarray(xs, float)
    return np.stack([xs, ys], axis=1)


def test_classify_tiles():
    assert MO.classify(_path(np.linspace(0, 30, 21))).kind == "down"
    assert MO.classify(_path(np.linspace(0, -30, 21))).kind == "up"
    assert MO.classify(_path(np.zeros(21), np.linspace(0, 40, 21))).kind == "sideways"
    assert MO.classify(_path(np.random.default_rng(1).normal(0, 0.5, 21))).kind == "still"
    rep = MO.classify(_path(25 * np.sin(np.linspace(0, 2 * np.pi, 21))))   # down and back up within the tile
    assert rep.kind == "back_and_forth" and abs(rep.dy) > abs(rep.dx)


@video
def test_squat_set_alternates_up_and_down(tmp_path):
    """session_02 s3 (217-277 s) is a barbell squat set: the head goes up and down with every rep."""
    kinds = [m.kind for m in MO.marks("session_02", [222 + 2 * i for i in range(24)])]
    vertical = sum(k in ("up", "down", "back_and_forth") for k in kinds)
    assert vertical >= 16 and kinds.count("sideways") <= 3


@video
def test_contact_sheet_with_marks_keeps_size_and_explains_them(tmp_path):
    args = {"t_start": 220, "t_end": 250, "n_frames": 6, "cols": 3, "tile_long_side": 160}
    plain = Environment("session_02", run_dir=tmp_path / "a").call("contact_sheet", args)
    marked = Environment("session_02", run_dir=tmp_path / "b", motion_marks=True).call("contact_sheet", args)
    assert not marked.error
    assert marked.images[0].image.size == plain.images[0].image.size
    assert "motion marks" in marked.images[0].caption and "blue arrow" in marked.text
    assert "blue arrow" not in plain.text
