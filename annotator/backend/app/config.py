from __future__ import annotations

import os
import re
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
ANNOTATOR_DIR = BACKEND_DIR.parent
REPO_ROOT = ANNOTATOR_DIR.parent

# The shared workout_log package (repo root) holds the annotation -> workout log conversion.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Everything about the dataset lives in data/ (see PROJECT.md §9.1).
DATA_DIR = Path(os.environ.get("WT_DATA_DIR", REPO_ROOT / "data")).resolve()
SESSIONS_PATH = DATA_DIR / "sessions.json"          # built by data/scripts/build_session_manifest.py
PROXY_DIR = DATA_DIR / "proxies"                    # built by data/scripts/make_proxies.py
ANNOTATIONS_DIR = DATA_DIR / "annotations"          # human ground truth (committed to git)
TAXONOMY_PATH = ANNOTATIONS_DIR / "exercise_types.json"

DATASET_NAME = os.environ.get("WT_DATASET_NAME", "Workout Tracker")
TOOL_VERSION = "0.3.0"

# Session ids end up in file names, so keep them simple.
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def ensure_data_dirs() -> None:
    ANNOTATIONS_DIR.mkdir(parents=True, exist_ok=True)
