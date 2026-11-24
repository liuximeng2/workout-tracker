# Workout Tracker: Project Overview

> **Status:** Draft v0.8 (2026-11-24). This is a living document. Decisions made so far are marked ✅ in §10. The remaining open questions still need team input.

## 1. One-line summary

Build and **evaluate** an AI agent that watches a first-person workout video (recorded on Meta Ray-Ban glasses) and produces a **complete, second-by-second log of the session**: when the user is exercising, which exercise it is, the weight, the reps per set, and how long they rest. The output is a workout log the user could save directly.

## 2. Motivation

Logging a gym session by hand is tedious and gets skipped. AI glasses already record what the wearer sees, so in principle the log could be written automatically. First-person (egocentric) video makes this hard:

- The user's body is mostly **out of frame**. We see hands, the equipment, the floor, the ceiling and mirrors, not a full skeleton.
- The camera moves with the head, so there's a lot of **motion blur, odd angles and occlusion**.
- Rep counting has to come from **indirect cues**: periodic camera motion, the weight stack moving, dumbbells passing through view, the view bobbing during squats.
- Weight has to be **read off the equipment**: dumbbell labels, plate colors and sizes, the pin position on a stack, machine displays.

The project is about how well current AI agents (VLMs and agentic pipelines built on them) handle this, and how we measure it.

## 3. Goals

### Primary goal

Given **only the video frames** of a session (no audio), the agent outputs:

1. **A full timeline segmentation.** Every second of the session gets exactly one activity label (see §5.1).
2. **A structured workout log.** For every `exercising` interval:
   - Exercise type (e.g. *dumbbell bench press*, *lat pulldown*), or **unknown**
   - Equipment (dumbbell, barbell, cable, machine, bodyweight, …)
   - Weight in lb (for dumbbells: one dumbbell), or **unknown**
   - Rep count (full reps only), or **unknown**
   - Set number within that exercise
3. **Derived session statistics.** Rest between sets and between exercises, total working time, total volume (sets × reps × weight), session duration.

### Secondary goals

- **An evaluation framework.** Human ground-truth annotations (collected with our own annotation tool, §6), metrics and a harness, so any agent or model can be scored on the same footing. This is the core deliverable of an *agent evaluation* project.
- **A comparison of operating modes.** Offline (whole video) vs. streaming (incremental chunks); see §4.
- **Error analysis.** Where agents fail (rep counting, weight reading, exercise confusion, boundary timing) and why.

### Non-goals (for now)

- Form correction and injury-risk feedback
- Real-time, on-device deployment on the glasses themselves
- Multi-person tracking (spotters, trainers)
- Cardio metrics such as distance, pace and heart rate
- Audio understanding (audio is dropped, §8)

## 4. Operating modes

We plan to build and compare two settings.

### Mode A: Offline (whole-session), the starting point

- Input: the entire session. The glasses split a session into many clips (§7), so these are stitched back to back into one continuous session timeline using `data/sessions.json`.
- The agent may look at any part of the video, in any order, as many times as it likes (subject to a compute/token budget).
- This is the simpler setting and gives an upper bound on achievable accuracy.

### Mode B: Streaming (incremental), the target setting

- The video arrives in **chunks**, simulating a live feed. Ideally one chunk is one **block**: a single exercising, setup or rest segment. In a live setting the block boundaries are themselves unknown, so how to cut chunks (fixed windows vs. detected blocks) is part of the exploration.
- The agent keeps a **running state**: the current activity, the in-progress set and rep count so far, and the log so far. As a starting point it keeps the video of the **past 2 blocks**; older video is dropped. This is open to exploration.
- Once an interval is closed (a set ends, say), the agent **commits** that log entry, and the raw video for it **can be discarded**. Only the compact state and log are carried forward.
- The agent may revise the current, open interval but not committed ones, or only within a bounded look-back window (TBD).
- Still to explore: chunk overlap, how many past blocks to keep, and the allowed latency before an entry is committed.

**What we want to learn:** how much accuracy is lost in streaming vs. offline mode, and the trade-off between latency, cost (tokens/compute) and accuracy.

## 5. Output specification

### 5.1 Activity labels (keep it simple)

Every second of the stitched session gets exactly one label. We start with **three labels** and only split them further if we need to.

| Label | Meaning |
|---|---|
| `exercising` | Actively performing a set, from the first rep to the last rep |
| `setup` | Getting ready for a set where the equipment is visible and being handled: picking up dumbbells, loading plates, setting the pin or seat. These are the moments when the weight is most readable. |
| `rest` | Everything else: resting between sets, walking between stations, phone, idle, water, washroom, stretching |

> Later we can split `rest` into sub-labels (e.g. `transition`, `break`) without re-annotating from scratch, as long as the annotation tool lets us add a free-text note to any segment.

### 5.2 Structured log format (proposed)

```json
{
  "session_id": "session_01",
  "segments": [
    {"start": 0.0,  "end": 42.5,  "label": "rest"},
    {"start": 42.5, "end": 61.0,  "label": "setup"},
    {"start": 61.0, "end": 95.3,  "label": "exercising", "set_id": "s1"},
    {"start": 95.3, "end": 180.3, "label": "rest"}
  ],
  "sets": [
    {
      "set_id": "s1",
      "exercise": "dumbbell_bench_press",
      "equipment": "dumbbell",
      "weight": {"value": 25, "unit": "lb"},
      "reps": 10,
      "reps_not_counted": 1,
      "set_index_within_exercise": 1,
      "start": 61.0,
      "end": 95.3
    },
    {
      "set_id": "s2",
      "exercise": null,
      "equipment": "machine",
      "weight": null,
      "reps": 12,
      "set_index_within_exercise": null,
      "start": 210.0,
      "end": 248.0
    }
  ],
  "summary": {
    "total_duration_s": 2078.7,
    "total_exercising_s": 840,
    "exercises": ["dumbbell_bench_press"],
    "total_sets": 12
  }
}
```

Notes:

- Times are seconds on the **stitched session timeline**: the clips are played back to back, and clip *k* starts at the sum of the durations of clips 1…*k*−1 (`session_offset_s` in `data/sessions.json`). Segments may span clip boundaries.
- **Weight is in lb.** For dumbbells it's the weight of **one** dumbbell (both are assumed equal, so a pair of 25s is 25 lb). For a barbell it's bar + plates, and for a machine it's the stack setting.
- **Barbell sets are scored on plates per side.** The bar's weight usually can't be seen (the bar in `session_01` is 25 lb, not the standard 45 lb), so for bar-loaded equipment (barbell, EZ bar, Smith machine) the weight object also carries `"bar"` and `"per_side"` = (value − bar) / 2, e.g. `{"value": 75, "unit": "lb", "bar": 25, "per_side": 25}`. The scorer compares `per_side`; an agent only needs to output `per_side` for these sets.
- **Ground-truth weight means "visible".** Annotators enter a weight only when the video lets you work it out (in the set, its setup, or carried over from an earlier set with no change since), and leave it `null` otherwise. So `weight: null` in the ground truth means the correct answer is to abstain.
- **Reps count full reps only.** Partial and failed reps are recorded (`reps_not_counted`) but not counted. One-arm / one-leg exercises count as 1: a left + right pair is one rep, and both sides together are one set.
- Exercise names come from a vocabulary of the **major gym exercises** (`data/annotations/exercise_types.json`). Annotators can add missing ones while annotating.
- **Abstaining:** `exercise: null`, `weight: null` and/or `reps: null` mean "can't tell from the video". This is preferred over a wrong guess, and the scoring in §6.2 rewards it.
- **Reps can be unknown too.** When the video doesn't show the reps well enough to count them (e.g. the camera points away), the annotator ticks Unknown and the set has `reps: null`. Like exercise and weight, `reps: null` in the ground truth means the correct answer is to abstain.

## 6. Ground truth and the human annotation tool

### 6.1 Annotation tool requirements

**Input and playback**

- Load a session from `data/sessions.json` and play its clips back to back on one continuous session timeline. Clip boundaries are shown as faint markers only.
- Playback speed control (0.25× to 4×), frame stepping and scrubbing. Audio is muted.
- Videos are shown at their real orientation. Footage is downscaled for smooth playback, but timestamps refer to the original video.

**Labeling**

- Mark segment boundaries at the current playhead with keyboard shortcuts (e.g. `E` = exercising, `S` = setup, `R` = rest). The timeline must stay gap-free.
- Drag boundaries to adjust them, and split or merge segments.
- For each `exercising` segment, a set form: exercise (from the vocabulary, searchable, with "add new"), equipment, weight in lb or "unknown", reps or "unknown", and an optional note.
- Mark each rep's **start and end** with `A` / `D` while the video plays, as in the team's existing rep annotator, and mark it Full, Partial or Failed. The rep count is the number of Full reps, and rep timing can be scored later.
- A free-text note on any segment (e.g. "washroom", "phone"), so `rest` can be split into sub-labels later.

**Output**

- Export JSON in **exactly the §5.2 schema**, so a ground-truth file and an agent's prediction can be scored by the same script.
- Autosave and resume. Record the tool version in the file. There is one shared annotation per session.
- Validation before export: no gaps or overlaps, every `exercising` segment has a set entry, and reps > 0 unless reps are ticked Unknown.

**Process**

- The person who did the workout annotates their own session, or at least checks it, since only they know the true weights and reps.
- A second annotator labels at least part of a session independently, to measure inter-annotator agreement (boundary differences, rep-count differences). This also tells us what accuracy is realistic to expect from an agent.
- Short written **annotation guidelines** to go with the tool. For example: a set starts at the first rep's movement, and racking the weight counts as `setup`/`rest`.

### 6.2 Metrics

> **Start simple.** The first scorer reports only a few easy-to-read numbers: per-second label accuracy, and per set whether the exercise, weight and rep count are each exactly right (plus rep-count error). The full list below is a menu of candidates. Which ones we keep, and the wrong-answer penalty, will be decided later.
>
> **Implemented (v1, `eval/`):** label accuracy and exercising F1 over 0.1 s samples, on **exercising vs. not exercising** (setup is merged into rest; the three-label numbers are kept as a diagnostic, and a weight-change metric may replace setup scoring later); set precision / recall / F1 with one-to-one matching at temporal IoU ≥ 0.5; for exercise, weight and reps on matched sets, a selective score of +1 correct, −penalty wrong, 0 abstained (default penalty 1, `--wrong-penalty`), **normalized by the number of matched sets whose ground truth has a value**, so a perfect log scores 1 and always abstaining scores 0. Answering when the ground truth is `null` counts as wrong. Weight and reps need an exact match; ±5 lb / ±10 % and rep MAE / ±1 are diagnostics only. Exercise needs the exact name; a lenient family accuracy (`eval/exercise_families.json`) is reported alongside. Log accuracy = true sets matched with all three fields right (both `null` counts as right) ÷ true sets. Every rule, with worked scenarios, is in [`docs/scoring.html`](docs/scoring.html).

| Aspect | Metric(s) |
|---|---|
| Timeline segmentation | Per-second accuracy and macro-F1 over {exercising, setup, rest}; segmental edit score; boundary F1 at ±1 s / ±3 s / ±5 s tolerance |
| Set detection | Precision / recall / F1 of detected sets (a predicted set matches a true set if their temporal IoU ≥ 0.5) |
| Exercise recognition | Selective score (below); accuracy on answered sets; abstention rate; confusion matrix |
| Rep counting | Mean absolute error (MAE), exact-match %, off-by-one % |
| Weight estimation | Selective score (below); exact-match % and within ±5 lb / ±10 % on answered sets; abstention rate |
| Rest timing | MAE of rest duration between consecutive sets |
| End-to-end log | "Log accuracy": fraction of sets where exercise, reps and weight are all correct |
| Efficiency | Wall-clock time, API cost / tokens, frames processed |
| Streaming only | Commit latency (time from true set end to log entry), accuracy delta vs. offline, revision count |

**Selective scoring (abstaining over guessing).** For exercise and weight, each matched set could score **+1 if correct, 0 if abstained, −1 if wrong** (the penalty size is still to be decided). Under this rule an agent that always abstains scores 0, and guessing only pays off when the agent is right more often than wrong. We also report coverage (the fraction answered) and accuracy on answered sets, so the trade-off is visible.

### 6.3 Baselines and agents to compare (initial ideas)

- **Naive VLM baseline:** sample frames uniformly, put them all in one prompt, ask for the log.
- **Agentic VLM:** an agent with tools such as `get_frames(t_start, t_end, fps)`, `zoom(frame, region)` and `motion_signal(t_start, t_end)`. It first does a coarse pass to find intervals, then zooms in to count reps or read weights, often during `setup` segments.
- **Hybrid:** classical signal processing for reps (e.g. periodicity in optical flow or camera motion) combined with a VLM for exercise and weight recognition.
- Different backbone models (e.g. Claude, Gemini, GPT, open-source VLMs) compared under the same harness.

## 7. Data

### 7.1 Current raw data (`data/raw_recorded_data/`)

- Recorded on **Meta Ray-Ban** glasses. Each recording is capped in length, so a session is saved as many clips.
- **20 clips → 2 sessions.** The clips were grouped by recording timestamp (`com.apple.quicktime.creationdate`; the `creation_time` tag is the export time, not the recording time) using `data/scripts/build_session_manifest.py`, which writes `data/sessions.json`.
- Portrait orientation, roughly 1376×1840 to 1616×2144. Some clips report 120 fps in their metadata, but every clip actually holds about 30 fps of frames.
- Session timing uses each clip's **video** duration. The audio track can run up to about 0.6 s longer, and audio is dropped.
- About 5.1 GB in total. This is too large to commit to git, so it should go in Git LFS, a shared drive, or cloud storage.
- All clips are **HEVC (H.265)**. Not every browser can play HEVC, and 120 fps at about 2K is heavy to scrub through, so the annotation tool uses lower-resolution H.264 copies (`data/scripts/make_proxies.py`).

| Session | Date (UTC) | Clips | Stitched duration |
|---|---|---|---|
| `session_01` | 2026-11-08 | 12 | 34.6 min (2078.7 s) |
| `session_02` | 2026-11-09 | 8 | 31.3 min (1876.0 s) |

The time between clips was idle time that was deliberately not recorded, so each session is the clips stitched back to back in recording order.

### 7.2 Data we likely still need

- **More sessions: the target is 10 in total** (8 more), so the dev/test split and streaming experiments aren't based on just two.
- Variety: different exercises, gyms, lighting and users.
- A held-out test split that nobody tunes prompts on.

## 8. Key requirements and constraints

1. **Input is the video frames only.** No audio, IMU data, user-supplied workout plan or manual hints. The clips of a session are given already stitched in recording order.
2. **Full coverage.** The timeline must cover every second of the stitched session with no gaps or overlaps.
3. **Structured, machine-readable output** in the §5.2 schema, the same schema the annotation tool exports, so scoring is automatic.
4. **Abstain over guessing** on exercise and weight when they aren't recognizable (§6.2).
5. **Reproducibility.** Fixed prompts, model versions, frame-sampling settings and random seeds are logged for every run.
6. **Cost awareness.** ~35 min at 30 fps is ~62,000 frames, so agents must sample or select frames. Cost per session is a reported metric.
7. **Privacy.** Gym footage may contain other people's faces and screens. Agree on handling before anything is shared outside the team or sent to third-party APIs.

## 9. Repository layout and roadmap

### 9.1 Directory layout

```
workout-tracker/
├── PROJECT.md                     goals, schema, metrics (this file)
├── README.md                      setup + how to run everything
├── pyproject.toml                 Python package + pinned dependencies (planned)
│
├── data/                          everything about the dataset
│   ├── README.md                  data conventions: timeline, units, how to add a session
│   ├── scripts/
│   │   ├── build_session_manifest.py   clips → sessions.json
│   │   └── make_proxies.py             sessions → stitched playback videos
│   ├── raw_recorded_data/         original .MOV clips                         [not in git]
│   ├── proxies/                   stitched 720×960 30 fps videos               [not in git]
│   ├── cache/                     extracted frames for agents                  [not in git]
│   ├── sessions.json              clip → session mapping                       [git]
│   ├── splits.json                which sessions are dev / test                [git]
│   └── annotations/               human ground truth                           [git]
│       ├── guidelines.md          labeling rules (when a set starts, weight, rep counting, …)
│       ├── exercise_types.json    exercise taxonomy with stable IDs
│       └── <session_id>.json
│
├── schema/                        the §5.2 log format, shared by the annotator, the agents and the scorer
│   ├── workout_log.schema.json    JSON Schema of the log
│   ├── convert.py                 annotation file → log (the annotator's export uses it too)
│   └── validate.py                schema + timeline / set / vocabulary checks
│
├── annotator/                     human annotation tool (an app, so not under data/)
│   ├── dev.sh                     starts backend + frontend
│   ├── backend/                   FastAPI: sessions, annotations, taxonomy, export, video
│   └── frontend/                  React + TypeScript (Vite)
│
├── agents/                        the systems under test
│   ├── common/                    video I/O, frame sampling, model clients, output validation
│   ├── naive_vlm/                 baseline: sample frames evenly → one prompt
│   ├── agentic/                   coarse pass, then zoom in with tools
│   ├── hybrid/                    motion signal for reps + VLM for exercise and weight
│   └── streaming/                 wrapper that feeds any agent chunks (≈ one block each) and keeps the past 2 blocks
│
├── eval/
│   ├── metrics.py                 segmentation, set matching, reps, selective scoring
│   ├── score.py                   prediction + ground truth → metrics.json
│   ├── examples.py                worked scoring scenarios (tested, and drawn in docs/scoring.html)
│   ├── baselines.py               trivial predictions (gt, all_rest, gt_segments_abstain) to sanity-check the scorer
│   ├── exercise_families.json     exercise → family, for the lenient exercise metric
│   ├── agreement.py               agreement between two human annotators
│   └── run.py                     run agent × model × session, then score
│
├── configs/                       one YAML per experiment: agent, model, fps, chunk size, budget
├── runs/                          output of each run                           [not in git, except summaries]
│   └── <date>_<agent>_<model>/
│       ├── config.yaml            exact settings + git commit
│       ├── predictions/<session_id>.json
│       ├── metrics.json
│       └── logs/                  prompts, responses, token counts, cost
├── docs/                          scoring.html (how scoring works) + the script that builds it
├── reports/                       analysis notebooks, figures, final write-up
└── tests/                         scorer unit tests (hand-built cases with known answers)
```

Principles:

- **Data in one place:** everything that defines the dataset, including inputs, the scripts that prepare them and the human labels, lives in `data/`. Only the small, valuable parts are committed.
- **Three independent stages:** agents, scoring and runs are kept apart. Agents only write prediction files, the scorer only compares a prediction with the ground truth, and every run records its exact settings so it can be reproduced.
- **One schema:** the annotator, the agents and the scorer all read and write the same §5.2 format.
- **Streaming as a wrapper:** streaming mode wraps an agent instead of being a separate agent, so the offline-vs-streaming comparison holds the model logic fixed.

### 9.2 Roadmap

1. **Restructure + annotator:** move to the layout above, rebuild the annotator, and write `data/annotations/guidelines.md`. ✅ Done.
2. **Ground truth:** annotate both sessions, with a second annotator on part of one to measure agreement. Record and annotate more sessions as they come in (target: 10).
3. **Scoring:** write `schema/` and `eval/` with unit tests, before any agent, so "good" is defined first. ✅ Done (v1).
4. **Baseline:** build `agents/common` and the `naive_vlm` baseline, plus the first scored run.
5. **Main agents:** add `agentic` and `hybrid`, then error analysis.
6. **Streaming:** build the wrapper and compare offline vs. streaming.
7. **Write-up:** ablations (frame rate, chunk size, model) and the final report.

## 10. Decisions and open questions

**Decided ✅**

- ✅ The raw data is 2 sessions (12 and 8 clips), grouped by recording time.
- ✅ The glasses are Meta Ray-Ban.
- ✅ Labels start simple: `exercising`, `setup`, `rest`.
- ✅ The time between clips was idle time the user deliberately didn't record, so clips are stitched back to back with no gaps: `session_01` is 34.6 min and `session_02` is 31.3 min.
- ✅ The `mcp_` filename prefix is an AirDrop/phone artifact with no meaning, so it's ignored.
- ✅ Weight is in **lb**. For dumbbells it's the weight of **one** dumbbell (both assumed equal); for a barbell, bar + plates; for a machine, the stack setting.
- ✅ Abstaining on exercise or weight is rewarded over a wrong guess.
- ✅ Ground-truth weight is filled in only when the video shows it (including carried over from an earlier set); otherwise it's Unknown, even if the real weight is known.
- ✅ Barbell sets are scored on plates per side, not the total, since the bar's weight isn't visible. The annotator records the bar's weight separately.
- ✅ Audio is dropped.
- ✅ We'll build our own human annotation tool, and it exports the same schema as the agent.
- ✅ Exercise vocabulary: the major gym exercises for now; annotators can add more while annotating.
- ✅ Reps can be marked Unknown when the video doesn't let you count them; the set then has `reps: null`.
- ✅ Only full reps count; partial and failed reps don't. One-arm / one-leg exercises count as 1 (a left + right pair is one rep).
- ✅ Streaming: a chunk is ideally one block (exercising / setup / rest segment), and the agent keeps the past 2 blocks. Open to exploration.
- ✅ Metrics: start with very simple ones (§6.2). Decide on the full set, including the wrong-answer penalty, later.
- ✅ Dataset target: 10 sessions in total.
- ✅ Scoring v1 (§6.2): `null` ground truth + an answer = wrong (−1); weight exact (±5 lb / ±10 % as diagnostics); exercise exact plus a family metric; selective score normalized by answerable sets.
- ✅ The headline timeline metric ignores setup (merged into rest): setup is annotated unevenly, and its use, reading the weight, is scored by the weight field. Three-label numbers stay as a diagnostic.
- ✅ No dev/test split for now (nothing is trained): agents are developed and scored on all annotated sessions, and that is stated in the write-up. Sessions recorded later can become a held-out test set.
- ✅ Python: `uv` + `pyproject.toml` at the repo root (the annotator backend keeps its own venv).

**Still open**

- [ ] Which models and budgets are we comparing?
- [ ] How should supersets (alternating two exercises) be labeled?
- [ ] Final metric set and the wrong-answer penalty for abstention scoring (after the simple first version).
- [ ] Keep the name `data/raw_recorded_data/`, or shorten it to `data/raw/`?
