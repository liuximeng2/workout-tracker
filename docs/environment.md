# The agent environment

The environment is what every agent in this project runs in: one workout session, a set of tools that show
the video as images and build the log, a budget, and a trace of everything that happened. It knows nothing
about models. A **policy** (an LLM loop, a fixed script, a future agent) drives it and is scored on the
log it leaves behind, the cost and the wall-clock time.

Design decisions and their reasons: `docs/harness_plan.md`. Scoring: `docs/scoring.html`. Current
version: `ENV_VERSION` in `agents/env/environment.py` (recorded in every trace and run).

```
agents/env/
  environment.py   Environment: lifecycle, tool dispatch, budget check, state block
  tools.py         tool specs (OpenAI function format), caps, implementations
  frames.py        on-demand decoding from data/proxies (and the original video for zoom)
  draft.py         DraftLog: the painted timeline and the set entries
  budget.py        Budget (limits) and Meter (what was spent)
  trace.py         JSONL trace + saved images
  memory.py        image memory policy for LLM conversations
  motion.py        camera-motion marks for contact sheets (optional)
  llm_policy.py    LLMPolicy (tool-calling loop) and helpers shared with other LLM policies
  scripted.py      ScriptedPolicy, oracle plan, run_episode
agents/single_pass.py      SinglePassPolicy (the baseline: whole session as contact sheets, one model call)
agents/prompts/            system prompt templates
```

## An episode

```python
from agents.env import Budget, Environment, run_episode
from agents.env.llm_policy import LLMConfig, LLMPolicy

env = Environment("session_01", budget=Budget(usd=1.0, steps=40, wall_s=600), run_dir=Path("runs/x"))
log = run_episode(env, LLMPolicy(LLMConfig(provider="fireworks", model="accounts/fireworks/models/kimi-k3")))
```

`run_episode` calls `env.start()`, `policy.run(env)` (returns a stop reason) and `env.end(reason)`, which
returns the final log in the §5.2 schema (`schema/workout_log.schema.json`). The log is whatever the draft
holds at that moment: an agent that runs out of budget is scored on its draft.

What the agent is given up front (decided in the plan): the session duration, the exercise vocabulary
(`data/annotations/exercise_types.json`), the annotation rules from `data/annotations/guidelines.md` and the
kg→lb table from `agents/README.md`. Nothing else: no ground truth, no metadata, no audio.

**Stop reasons:** `finished` (the agent called `finish`), `budget_usd` / `budget_steps` / `budget_wall`
(hard stop), `idle` (no tool calls for N turns), `model_error` (the provider failed after retries),
`plan_done` (a scripted plan ran out), `no_tool_calls`, `crash` (a bug; the trace has the traceback).

## Time

All times are **seconds on the session timeline**, from 0 to `env.duration` (the manifest duration in
`data/sessions.json`, equal to the annotation's). Sessions are made of several clips; the environment
maps session time to clips itself. Every image is labeled with its time in the same unit ("183.4s").
Frames can be requested up to `env.viewable_until` (a few ms shorter on some sessions); later times snap to it.

## Tools

Viewing tools return images; log tools change the draft. All arguments are validated, and a bad call
returns `Error: ...` as its text (the agent can fix it and try again); it never ends the episode.

| Tool | Arguments | Returns | Caps |
|---|---|---|---|
| `view_frame` | `t`, `long_side`=480 | one frame from the proxy | long_side 160–960 |
| `contact_sheet` | `t_start`, `t_end`, `n_frames`=16, `cols`=4, `tile_long_side`=320 | `n_frames` evenly spaced frames (both ends included) tiled row by row, each labeled | 2–36 frames, 1–8 cols, tiles 96–480 px, sheet ≤ 2048 px |
| `zoom` | `t`, `box`=[x0,y0,x1,y1] (fractions), `long_side`=768 | a crop of the **original** full-resolution video | long_side 160–1024, box sides ≥ 0.05 |
| `add_set` | `start`, `end`, `exercise`, `equipment`, `weight_lb` or `per_side_lb`, `reps` | the new `set_id` | set ≥ 1 s, no overlap with another set |
| `update_set` | `set_id` + any fields (incl. start/end) | | |
| `delete_set` | `set_id` | | range becomes rest |
| `label_range` | `start`, `end`, `label` = setup \| rest | | can't cover a set |
| `update_notes` | `text` | | ≤ 4000 chars, replaces the notes |
| `finish` | | ends the episode | |

- **Frames** come from the 720 px proxies (`data/proxies/`) with the letterbox cropped off (YouTube 16:9
  sits inside a 4:3 proxy). `zoom` reads the source clip, so box fractions refer to the same picture.
  Decoding is on demand with ffmpeg; one frame ≈ 0.04 s, a 36-frame sheet ≈ 0.4 s on an M-series Mac.
  ffmpeg processes are capped process-wide at the core count (`frames.FFMPEG_SLOTS`).
- **Fields** use `null` for "the video doesn't show it"; abstaining scores 0, a wrong value −1. Exercise
  must be an exact vocabulary name. Weight in lb: `per_side_lb` for barbell / EZ bar / Smith machine (plates
  on one side), otherwise `weight_lb` (one dumbbell; the stack or display value).
- **Motion marks** (optional, `Environment(..., motion_marks=True)` or `motion_marks: true` in a run config):
  every contact-sheet tile gets an arrow for how the camera (the wearer's head) moved during the tile's time
  (blue up, orange down, violet sideways, green double arrow = moved and came back, ring = still), and the
  tool result explains them. Measured, not guessed: the proxy is decoded at 10 fps at 180 px, frames are
  aligned by phase correlation, slow drift is removed (`motion.py`). A squat set shows as a regular
  up/down alternation although the bar is out of view. Costs about 0.5 s per sheet; image size unchanged.
- Pick a subset with `Environment(..., tools=[...])` or `tools:` in a run config. `VIEWING`, `LOGGING` and
  `ALL_TOOLS` are exported. Specs for the model: `env.tool_specs()`.

**Calling tools from a policy:** `env.call(name, args)` for one, `env.call_many([(name, args, call_id), ...])`
for a turn. In `call_many` the viewing calls run in parallel and the log calls then run in the order given,
so a turn costs the time of its slowest viewing call. Each returns a `ToolResult(text, images, error, finish)`;
images are `ToolImage(image_id, kind, image, caption, times)` with a PIL image.

## The draft log

The timeline starts as one `rest` segment over [0, duration] and is **painted**: `add_set` paints its range
`exercising`, `label_range` paints setup or rest, and the timeline never has gaps or overlaps. A set owns its
range; nothing else can paint over it, and two sets can't overlap. `env.state_text()` is the block an LLM
policy shows after every turn:

```
=== STATE ===
Budget used: $0.123 of $1.000 · 7 of 40 model calls · 65s of 600s wall-clock
Session duration: 500.1s
Timeline:
      0.0-   28.5s  rest
     28.5-   42.0s  exercising (s1)
...
Sets:
  s1  28.5-42.0s  exercise ? · cable · weight ? · ? reps
Notes: (empty)
```

## Budget and time

`Budget(usd, steps, wall_s)`: any subset; none = a free run. It's a **hard stop**: `env.check_budget()` before
every model call returns a reason once a limit is reached, and the policy must stop. LLM calls also get a
timeout equal to the wall-clock left, so a slow provider can't run past the limit.

The `Meter` splits wall-clock into `model_s` (model calls, including failed ones and retry waits), `tool_s`
(tool turns) and `overhead_s` (the rest). Cost comes from token counts and the price tables in
`agents/providers/__init__.py` (Sail reports prices through its API; Fireworks prices are hand-entered,
including cached input). Calls with an unknown price are counted in `usd_unknown_calls`.

Timed comparisons: run episodes one at a time (`concurrency: 1`), since episodes share the CPU for decoding.

## Trace

`runs/<run>/rep<k>/traces/<session>.jsonl`, one event per line, each with `t` (s since start) and `ts`:

| Event | Fields |
|---|---|
| `episode_start` | session, env version, git commit, duration, tools, caps, budget, policy config |
| `prompt` | the system prompt and the policy's config (LLM policies) |
| `model_call` | turn, tokens (input, cached, output, reasoning), latency, cost, finish reason, text, reasoning, tool calls, images in context, retry attempts |
| `tool_call` | name, args, result text, error, duration, images (id, kind, saved path, size, times shown) |
| `memory` | image ids dropped from the conversation |
| `budget` | which limit was hit, totals |
| `model_error` | error, attempts, latency |
| `crash` | error and traceback |
| `episode_end` | stop reason, totals, final log, notes |

Every image sent to a model is saved under `runs/<run>/rep<k>/images/<session>/`. `eval/efficiency.py` turns
a trace into the efficiency and strategy metrics (cost, calls, frames viewed, set coverage, wasted looks,
revisits, first look per set).

## Policies

A policy is any object with `name` and `run(env) -> stop_reason`.

- **`LLMPolicy`** (`llm_policy.py`): native tool calling. Each turn: budget check → model call → the
  turn's tool calls (parallel) → tool messages, then one user message with the turn's images (captioned)
  and the state block → image memory. Only the `max_images` most recent images stay in the conversation;
  older ones are replaced by their caption (`memory.py`), dropped `drop_batch` at a time. Config:
  `LLMConfig(provider, model, max_images, drop_batch, max_tokens, reasoning_effort, temperature,
  service_tier, stop_after_idle_turns, prompt)`.
- **`SinglePassPolicy`** (`agents/single_pass.py`): contact sheets of the whole session at a fixed
  rate, all sent in one model call; the model writes the log with the logging tools.
- **`ScriptedPolicy`** (`scripted.py`): a fixed list of tool-call turns. `oracle_plan(gt_log)` copies the
  ground truth, for testing the pipeline only.

Writing a new LLM policy: reuse `gen_kwargs`, `model_call` (one recorded call; returns a stop reason on
failure), `run_tool_calls` (parse and run a turn's calls) and `image_parts` from `llm_policy.py`, and
`build_system_prompt(env, prompt_file, max_images, **extra)` for a template in `agents/prompts/`.

**Prompt templates** are `str.format` templates with `{duration}`, `{activity_rules}`, `{rep_rules}`,
`{kg_table}`, `{vocabulary}`, `{max_images}`, `{budget}` and any extra keys the policy passes.
`system_v2.md` is the tool agent's prompt (survey → refine → read); `system_progressive_v1.md` replaces the survey with a window-by-window sweep and `system_progressive_motion_v1.md` adds how to read motion marks; `system_v3.md` adds what each lift looks like from the wearer's head, that the wearer is the lifter, a dense sheet only when set boundaries are unclear, and weight and reps as secondary; `single_pass_v1.md` is the baseline's.

## Providers

`agents/providers`: one OpenAI-compatible client per provider (`sail`, `fireworks`; keys in `.env`).
`chat()` retries capacity and server errors itself (up to 4 attempts, honouring Retry-After), records every
attempt and the waiting time, and never retries a timeout. `max_images(provider, model)` is the per-request
image limit (Fireworks 120; Sail 20, fewer for some models); `LLMPolicy` caps `max_images` to it.

## Running experiments

```
uv run python -m eval.run configs/tool_agent_kimi_k3_v2.yaml [--sessions a,b] [--repeats N] [--name suffix]
uv run python -m eval.summary
uv run python -m eval.viz runs/<run>          # rebuild the trajectory pages (eval/run.py builds them too)
```

A config names the policy (`llm`, `single_pass`, `oracle`) and its settings, the budget, the tools, the
sessions (`all` = every session with complete ground truth), repeats and concurrency. Output goes to
`runs/<timestamp>_<name>/`: the resolved config with env version and git commit, per repeat the predictions,
traces, images and metrics, and the headline numbers with their mean, min and max over repeats.

**Trajectory viewer** (`eval/viz.py`): `runs/<run>/rep<k>/viz/index.html` lists the sessions; each session page
shows the truth vs. the agent's final timeline with the exercise outcome per set, where the agent looked in
every turn (contact-sheet frames, view_frame, zoom, over the true sets), model and tool time per turn, cached vs.
uncached input tokens per turn (cache misses stand out), the set-by-set outcome table, and every turn's
reasoning, tool calls, results and images. Static HTML; images are linked from `rep<k>/images/`.

## Tests

`uv run pytest`: environment and tools (`test_env.py`), the LLM loop with a fake model
(`test_llm_policy.py`), the baseline (`test_single_pass.py`), runner and metrics
(`test_efficiency_run.py`), provider retries and cost (`test_providers.py`), scoring. No test calls an API;
tests that need videos are skipped when `data/proxies/` is missing.
