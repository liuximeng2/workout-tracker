# Harness environment: plan (v1)

The environment every agent in this project runs in (PROJECT.md §6.3, §6.4). Decisions agreed on 2026-11-24.

## Decisions

| Topic | Decision |
|---|---|
| Agent loop | Our own minimal loop on the OpenAI-compatible APIs (Sail, Fireworks) with native tool calling |
| Log and memory | The agent builds the log incrementally with tools (`add_set`, …) and keeps free-text notes; both are shown every turn |
| Parallelism | Several tool calls in one turn run concurrently. Sub-agents later |
| Tools in v1 | Visual tools only (`view_frame`, `contact_sheet`, `zoom`), plus log and notes tools. Signal tools (motion energy) later, as an ablation |
| Budget end | **Hard stop**: the draft log at that moment is scored |
| Tool parameters | Free within hard caps |
| Prior information | Exercise vocabulary, annotation guidelines, kg→lb table, session duration. **Not** the clip boundaries |
| Frames | **Decoded on demand** from the video at the exact requested time (no pre-extracted grid). Decoding time is recorded as tool time |
| Idle turns | `stop_after_idle_turns` (default 2): the episode ends after that many replies in a row without a tool call. `null` = never end automatically; send a reminder instead |
| Trace viewer | Later; traces are JSONL plus saved images for now |

## Architecture

- **Environment** (`agents/env/`): one session, the tools, the draft log, notes, budget and trace. Model-agnostic.
- **Policy**: acts through the environment. `LLMPolicy` is the tool-calling loop. `ScriptedPolicy` is a fixed plan of tool calls, used for the fixed-schedule baseline and for tests without API calls.
- Streaming (later) is an environment setting (`visible_until`) that limits what the tools can show.

```
agents/env/
  __init__.py      ENV_VERSION, Environment
  frames.py        on-demand decoding (proxy and source video), contact sheets, labels
  tools.py         tool specs (JSON schemas), caps, implementations
  draft.py         draft log (timeline painting, sets) and notes → §5.2 log
  budget.py        limits and meter (cost, steps, wall-clock)
  trace.py         JSONL trace + saved images
  memory.py        image-memory policy                      (M2)
  llm_policy.py    tool-calling loop                        (M2)
  scripted.py      ScriptedPolicy, oracle plan               (M1)
agents/fixed_schedule.py  fixed-schedule baseline         (M4)
agents/prompts/    system prompt template (M2)
eval/run.py        config × sessions × repeats → predictions, traces, metrics (M3)
eval/efficiency.py trace (+ ground truth) → efficiency and strategy metrics (M3)
configs/*.yaml     (M3)
```

## Tools

| Tool | Arguments | Caps | Returns |
|---|---|---|---|
| `view_frame` | `t`, `long_side` | 160–960 px | one frame (proxy), timestamp burned in |
| `contact_sheet` | `t_start`, `t_end`, `n_frames`, `cols`, `tile_long_side` | 2–36 tiles; tiles 96–480 px; sheet ≤ 2048 px | evenly spaced frames, each labeled with its time |
| `zoom` | `t`, `box` (x0, y0, x1, y1 in 0–1), `long_side` | ≤ 1024 px | crop of the **original** video (Ray-Ban ≈ 1440×1920, YouTube 1920×1080) |
| `add_set` | `start`, `end`, `exercise`, `equipment`, `weight_lb` or `per_side_lb`, `reps` | any field may be `null` | paints `exercising`, creates a set |
| `update_set` / `delete_set` | `set_id`, fields | | edit / remove (removal repaints `rest`) |
| `label_range` | `start`, `end`, `setup` or `rest` | can't paint over a set | paints the timeline |
| `update_notes` | `text` | ≤ 4,000 chars | replaces the notepad |
| `finish` | | | ends the episode |

- The timeline starts as all `rest` and is painted, so it is always gap-free.
- Arguments are validated: exercise names must be in the vocabulary or `null`, weights are in lb, barbell sets use `per_side_lb`. Invalid calls return an error message to the agent.

## Loop (M2)

```
system prompt: task, vocabulary, guidelines, kg→lb table, duration, tool rules, budget
loop:
  hard-stop check (usd, steps, wall_s)      → stop; the draft is scored
  model call (timeout = wall-clock left; reasoning_effort, max_tokens from config)
  tool calls of the turn run in parallel
  tool results (text) + one user message with the turn's images ("Image #12: contact_sheet(3:00–4:00, 16 frames)")
  state block: draft log table, notes, budget used / left
  image-memory policy
  stop on finish(), or after stop_after_idle_turns replies without a tool call
```

## Image memory (policy v1)

- At most K images in the conversation, K = min(provider cap, config). Sail caps are 6–20 per request (counting earlier turns); Fireworks 120.
- When over K, the oldest images are replaced by text stubs (`[image #3 removed: contact_sheet 3:00–4:00]`), several at a time, so the conversation prefix (and the provider's prompt cache) changes rarely.
- The agent is told that images are removed; the draft log and notes always survive.

## Budget and timing

- Limits: `usd`, `steps` (model calls), `wall_s`; any combination, or none (free run).
- Per model call: input / cached / output / reasoning tokens, cost, latency, finish reason. Per tool call: duration (a parallel batch counts as its slowest call).
- Episode wall-clock = model time + tool time + overhead. Timed runs pin Sail's tier to `asap`.

## Trace

`runs/<run>/traces/<session>.jsonl`, one JSON object per line: `episode_start` (config, `ENV_VERSION`, git commit), `model_call`, `tool_call` (args, result text, image ids, pixels, frame times covered, duration, error), `memory`, `budget`, `episode_end` (stop reason, totals, final log). Images sent to the model are saved to `runs/<run>/images/<session>/`.

## Evaluation (M3)

- `eval/efficiency.py`: cost, tokens, calls, wall-clock (model / tool / overhead), frames viewed, unique seconds viewed; with ground truth: set coverage (≥ 3 viewed timestamps inside a true set), wasted looks (share of viewed timestamps in rest), re-visits (within 1 s of an earlier one), time and cost to first look at each set.
- `eval/run.py --config configs/x.yaml`: predictions + traces → `score.py` + `efficiency.py` → `metrics.json`, and a summary comparing runs on accuracy vs. cost and time.

## Milestones

| | Deliverable | Done when |
|---|---|---|
| M1 | Environment core: on-demand frames, viewing tools, draft log + notes, state block, budget, trace, `ScriptedPolicy` | tests pass without API calls; a scripted episode gives a valid log and trace |
| M2 | `LLMPolicy`: tool calling, parallel tools, images in user messages, memory policy, hard stops | short real episodes on Kimi K3 (Fireworks), Kimi K3.1 Pro (Sail), Ember-1, DeepSeek ultrafast; compatibility table |
| M3 | `eval/run.py`, configs, `eval/efficiency.py`, merged metrics + summary | efficiency metrics tested on hand-built traces |
| M4 | Fixed-schedule baseline (scripted: contact sheets of the whole session at 0.5 fps, then one model call writes the log) | first fully scored run on all 7 sessions |
| M5 | First real agent (simple prompt), `docs/environment.md` | scored and compared with M4 |

## Status

**M1 done (ENV_VERSION 0.1.0).** `agents/env/`: environment, tools, draft log, budget, trace, scripted policy; `tests/test_env.py`.

Notes from building it:
- **Durations.** The agent labels [0, manifest duration] (equal to the annotation's); frames can be requested up to the shorter of that and the proxy length (they differ by a few ms).
- **Letterbox removed.** Proxies pad each clip to a fixed size (YouTube 16:9 sits in a 4:3 frame with 90 px bars). Frames are cropped to the picture before rendering, which saves ~25 % of pixels on YouTube sessions and makes `zoom` boxes refer to the same region of the original video.
- **Source resolution varies per clip** (Ray-Ban 1376×1840 to 1440×1920); `zoom` maps time to the right clip via `data/sessions.json`.
- **Decoding cost** (on demand, M-series Mac): one frame ≈ 0.04 s, a 16-frame sheet ≈ 0.2 s, a 36-frame sheet ≈ 0.4 s, a zoom from the original video ≈ 0.1 s, all small next to a 5–10 s model call.
- **Labels are in seconds** ("183.4s"), the unit every tool takes, so the agent never converts m:ss.

**M2 done (ENV_VERSION 0.1.0).** `agents/env/llm_policy.py` (loop), `agents/env/memory.py` (image memory), prompt v1 and a compatibility-check script (both since removed; v2 replaced v1); `tests/test_llm_policy.py` (fake model: tool execution, images, memory, idle stop, hard stop).

Compatibility check (2026-11-24, `yt_aawbyS0vPhI_p1`, 500 s, 11 sets; budget 12 calls / $0.50 / 300 s; prompt v1, reasoning_effort low):

| Model | Stop | Calls | Cost | Wall | Sets found | Label acc. | Set F1 | Notes |
|---|---|---|---|---|---|---|---|---|
| Kimi K3 (Fireworks) | finished | 11 | price unknown | 67 s | 3 | 42 % | 29 % | spent most calls viewing, logged little |
| Kimi K3.1 Pro (Sail) | finished | 7 | $0.10 | 48 s | 7 | 59 % | 78 % | good timing; all three cable exercises called tricep_pushdown |
| Ember-1 (Fireworks) | finished | 9 | $0.29 | 45 s | 5 | 44 % | 25 % | |
| DeepSeek V4.1 Flash ultrafast (Fireworks) | finished | 12 | price unknown | 39 s | 4 | 44 % | 40 % | |

All four handle native tool calls with images returned in a user message, parallel tool calls, and the image-memory stubs; no tool or API errors. Quality is an agent/prompt question (M5), not a harness one.

**M3 done.** `eval/run.py` (config × sessions × repeats → `runs/<ts>_<name>/`), `eval/efficiency.py`, `eval/summary.py`, `configs/`; `tests/test_efficiency_run.py` (hand-built trace, oracle run over all sessions scores 1.0).

Notes:
- **Retries are ours** (`agents/providers`, max_retries=0 on the client): up to 4 attempts on 408/409/429/5xx, Retry-After honoured, every attempt and wait recorded on the model call. Each attempt only gets the wall-clock left, so the hard stop holds; a failed call counts as model time.
- **Sail was unreliable on 2026-11-24** (one Kimi K3.1 Pro call 274 s, then a 504 after ~750 s). Timed runs use Fireworks for now.

**M4 done.** `agents/fixed_schedule.py` (`FixedSchedulePolicy`), `agents/prompts/fixed_schedule_v1.md`, `configs/fixed_schedule_kimi_k3.yaml`; `tests/test_fixed_schedule.py`. The model and tool-call plumbing is shared with `LLMPolicy` (`model_call`, `run_tool_calls`, `image_parts` in `llm_policy.py`).

First fully scored run (2026-11-24, Kimi K3 on Fireworks, 0.5 fps, 6×6 sheets of 320 px tiles = 7–32 images per session, reasoning_effort low, concurrency 1): `runs/20261124_231502_fixed_schedule_kimi_k3`.

| Label acc. | Set F1 | Exercise sel. | Weight sel. | Log acc. | $/session | Median wall | Input tokens/session |
|---|---|---|---|---|---|---|---|
| 72 % | 37 % | −0.26 | −0.45 | 0 % | $0.168 | 64 s | 22k–111k (~3.1k per sheet) |

- **Works on the Ray-Ban session with a clear structure** (session_01: 13/13 sets matched, set F1 92 %), weak elsewhere: sets are found roughly but the boundaries are often placed on the walk-around next to the set (session_02 squats: 150–180 s predicted for 76–145 s). One frame every 2 s doesn't separate a squat from walking around.
- **Exercise names are often confidently wrong** (leg_curl → chest_press_machine, decline_bench_press → leg_press), and weights are guessed despite the prompt (selective −0.45): the baseline shows why the agent needs to look closer and to abstain.
- **Decode contention.** With 4 episodes at once, ~1,000 single-frame ffmpeg calls per session pushed tool time to ~150 s (wall 195–225 s); alone a session decodes in ~16 s. ffmpeg processes are now capped process-wide (`FFMPEG_SLOTS` = cores) and timed decode-heavy runs use concurrency 1.


**M5 done.** `agents/prompts/system_v2.md` (survey → refine → read), `configs/tool_agent_kimi_k3_v2.yaml`, `docs/environment.md` (the reference for writing agents). Run 2026-11-24, Kimi K3 on Fireworks, budget $1 / 40 calls / 600 s per session, concurrency 1: `runs/20261124_233808_tool_agent_kimi_k3_v2`.

| System | Label acc. | Set F1 | Exercise sel. | Weight sel. | $/session | Median wall | Calls | Frames |
|---|---|---|---|---|---|---|---|---|
| Fixed schedule (M4) | 72 % | 37 % | −0.26 | −0.45 | $0.17 | 64 s | 1 | 808 |
| Tool agent v2 (M5) | 76 % | **51 %** | −0.35 | **−0.12** | $0.33 | 194 s | 13 | 743 |

- **Finding sets improved** (set F1 37 → 51 %; session_01 96 %, yt_8WUpBmG8iXM 31 → 69 %) with fewer frames than the baseline; all 7 episodes called `finish` within budget. Weights are now mostly left null (selective −0.45 → −0.12); 21 zooms in total.
- **It costs 2× and takes 3× the wall-clock**, nearly all model time (13 calls/session, 4–22 s each). Prompt caching covers 60–75 % of input tokens; each image-memory drop changes the prefix and the next call is a full-price miss (2–3× a normal turn).
- **Exercise naming is the main failure** (14 right, 31 wrong, 4 null of 49 matched sets), and the errors are about reading the first-person view, not the tools: bench press (lying under the bar, camera at the ceiling) logged 10× as hanging_leg_raise; dip → pec_deck, leg_curl → chest_press_machine, decline_bench_press → lat_pulldown. The model commits to an exercise instead of abstaining.
- **Missed sets in long, dense sessions** (yt_aawbyS0vPhI_p2: 15 predicted for 28 true; yt_CsV0JXqydQo_p2: 8 for 16): the survey at ~8 s per frame misses short sets, and the agent doesn't come back to check gaps.

Next levers: egocentric cues per exercise in the prompt (what the camera sees on a bench, under a bar, on a machine), a stronger "null unless sure" rule for exercise, a gap-check pass before `finish`, and a memory policy that drops less often (fewer cache misses).
