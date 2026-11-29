# workout-tracker

Evaluating AI agents that turn first-person (Meta Ray-Ban) workout video into a workout log. See **[PROJECT.md](PROJECT.md)** for goals, the output schema, the evaluation plan and the repository layout (§9).

## Requirements

- Python 3.10+, Node 18+
- `ffmpeg` / `ffprobe` (`brew install ffmpeg` on macOS)

## Setup (once)

The videos aren't in git. Get the raw `.MOV` clips from the team drive and put them in `data/raw_recorded_data/`. Then:

```bash
python3 data/scripts/build_session_manifest.py   # group clips into sessions -> data/sessions.json
python3 data/scripts/make_proxies.py             # one stitched playback video per session -> data/proxies/ (~5 min, ~1 GB)
```

### YouTube videos

To annotate a YouTube workout video, add it as a session (needs `yt-dlp`: `brew install yt-dlp`):

```bash
python3 data/scripts/add_youtube.py "https://www.youtube.com/watch?v=CsV0JXqydQo"   # -> data/raw_youtube/, session yt_<id> in data/sessions.json
python3 data/scripts/make_proxies.py
```

The session entry records the URL, so anyone can download the same video again with the same command.

## Annotating a session

```bash
./annotator/dev.sh            # first run installs dependencies; then open http://127.0.0.1:5180
```

Pick a session on the left, and follow the "How it works" steps in the sidebar. Every action has an on-screen button, and `?` shows all keyboard shortcuts. The essentials:

| Key | Action |
|---|---|
| `Space` · `5` | play / pause · 2× speed |
| `E` / `S` / `R` | from the playhead on: **exercising** / **setup** / **rest** |
| `A` … `A` … `D` | rep starts · next rep starts (closes the previous one) · last rep ends |
| `N` | jump to the next checklist item |
| `⌘Z` | undo |

Fill in each set's exercise, equipment and weight in lb (**one** dumbbell for dumbbell exercises), or tick *Unknown* if the video really doesn't show it. Work through the checklist until it's empty, then click **Mark session complete**. Everything autosaves to `data/annotations/<session_id>.json`; commit that file when you're done. Read [`data/annotations/guidelines.md`](data/annotations/guidelines.md) before your first session.

The annotator uses ports 8010 (API) and 5180 (UI), so it can run alongside the fpov-workout annotator (8000 / 5173). Override them with `WT_API_PORT` / `WT_UI_PORT`.

## Scoring

Python tooling uses [uv](https://docs.astral.sh/uv/): `uv sync` once, then:

```bash
uv run pytest                                   # all tests (no API calls)
uv run python -m eval.baselines                 # sanity baselines -> runs/baseline_*/predictions
uv run python -m eval.score --pred runs/baseline_all_rest/predictions --out runs/baseline_all_rest/metrics.json
uv run python docs/build_scoring_doc.py         # rebuild docs/scoring.html after changing the scorer
```

An agent writes one §5.2 workout log per session to `runs/<run>/predictions/<session_id>.json`. The scorer compares it with every annotation marked complete. Open [`docs/scoring.html`](docs/scoring.html) to see how each metric works, with worked examples.

## Running agents

API keys go in `.env` at the repo root (`FIREWORKS_API_KEY`, `SAIL_API_KEY`). One YAML per experiment in `configs/`:

```bash
uv run python -m eval.run configs/tool_agent_glm_5p3_flash_final.yaml   # all sessions -> runs/<ts>_<name>/
uv run python -m eval.run configs/windowed/windowed_glm_sheets_w60.yaml --sessions yt_aawbyS0vPhI_p1 --name check
uv run python -m eval.summary                                           # one row per run: accuracy, cost, time
uv run python -m eval.compare a=runs/<run> b=runs/<run> --pair a:b      # bootstrap CIs, paired differences
uv run python -m eval.merge runs/<base> runs/<patch>                    # patch re-run sessions into a run
open runs/<run>/rep1/viz/index.html                                     # trajectory viewer
```

The windowed agent (`policy: windowed`, configs in `configs/windowed*/`) reads its frames from a disk cache;
build it once with `uv run python data/scripts/build_frame_cache.py --fps 2 --long-side 320` (add `--fps 1` /
`--fps 4` for those cells). Its video arm uploads each clip to a private S3 bucket (`bucket`, `aws_profile` in
the config) behind a pre-signed URL and deletes it after the window.

### Agents

| Policy | What it does |
|---|---|
| `llm` (tool agent) | The model looks around the session itself with contact sheets, frames and zooms, and logs through tools |
| `single_pass` | The whole session as contact sheets in one call |
| `video_windows` | One 60 s video clip per call, a JSON answer per clip, no tools (video models only) |
| `windowed` | The harness shows the session in order, one 60 s window at a time, as a video clip or as contact sheets of the same frames; the agent logs through tools and calls `next_window` |

Current best (matched setting: windowed, sheets, 60 s, 2 fps, 320 px; 9 sessions × 3 rollouts): Kimi K3.1 Pro
on Sail, set F1 68%, about $0.53 per session with vision tools off; GLM 5.3 Flash is the cheap option (58%,
$0.09). With frames, windows and tools matched, video beats contact sheets only for Ember-1. Write-up in
`report/`.

How the environment, tools, budget and traces work: [`docs/environment.md`](docs/environment.md).

## Layout

```
PROJECT.md                     goals, schema, metrics, full planned layout (§9)
pyproject.toml                 Python package (uv)
schema/                        the §5.2 log format: JSON Schema, annotation -> log conversion, validation
agents/                        environment (env/), providers, prompts, policies (single_pass, video_windows, windowed)
configs/                       one YAML per experiment; windowed/, windowed_fps/, windowed_tools/, windowed_models/
eval/                          scorer, runner, efficiency metrics, compare (CIs), merge (patch runs), trajectory viewer
docs/                          environment.md, harness_plan.md, scoring.html + its build script
tests/                         unit tests (no API calls)
report/                        the write-up (LaTeX, ACL style)
runs/                          run outputs (not in git)
data/
  scripts/                     build_session_manifest.py, add_youtube.py, make_proxies.py, split_session.py,
                               build_frame_cache.py
  cache/frames/                pre-decoded frames for the windowed agent (not in git)
  sessions.json                clip -> session mapping
  annotations/                 human ground truth + exercise_types.json + guidelines.md
  raw_recorded_data/           raw clips (not in git)
  raw_youtube/                 downloaded YouTube videos (not in git)
  proxies/                     stitched playback videos (not in git)
annotator/
  dev.sh                       starts backend + frontend
  backend/                     FastAPI (Python)
  frontend/                    React + TypeScript (Vite)
```
