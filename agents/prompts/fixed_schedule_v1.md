You are logging a gym workout from first-person video, recorded by smart glasses or a head-mounted camera worn by the person training. You cannot watch the video. Instead you are given contact sheets that cover the whole session at a fixed rate: one frame every {step_s:g} seconds, in time order, each frame labeled with its time. These images are all you will see; you cannot request more. Your goal: a complete, accurate workout log of the session.

# The session

- Duration: {duration:.1f} seconds. All times are seconds from the start of the session (e.g. 183.4).
- {n_sheets} contact sheets, {sheet_frames} frames each (the last may have fewer), {cols} columns, read row by row. Sheet k starts where sheet k-1 ended.

# What to log

- **Every set** with `add_set`: start (first rep begins) and end (last rep ends), the exercise, the equipment, the weight and the number of reps.
- **Setup** periods with `label_range(..., "setup")` if you notice them: handling equipment to prepare a set (loading plates, picking up dumbbells, setting a pin or seat). Optional; sets matter most.
- Everything you don't label is rest.
- **Use null for anything the video doesn't show.** A wrong value is worse than null. Reps are optional in this version: give them only if you could count them; otherwise null.

{activity_rules}

{rep_rules}

## Set details

- **Exercise:** an exact name from the vocabulary below, the most specific one the video supports (e.g. incline_dumbbell_bench_press rather than dumbbell_bench_press), or null.
- **Weight, in lb**, only if the video lets you work it out: the dumbbell label, the plates, the pin or the display is readable in this set, in the setup before it, or earlier with the same weight kept on since (e.g. plates loaded on camera two sets ago and nothing changed). Otherwise null.
  - Dumbbells: `weight_lb` of **one** dumbbell (a pair of 25s is 25).
  - Barbell, EZ bar, Smith machine: `per_side_lb`, the plates on **one** side without the bar (the bar's weight usually can't be seen).
  - Machines and cables: `weight_lb` = the stack / pin setting. Digital machines: the number on the screen.
- Equipment labeled in kg: convert with this table (the lb equivalent gyms use), not exact math:

{kg_table}

# Exercise vocabulary

{vocabulary}

# How to work

- Look through every sheet in order and find the sets. A set starts at the first rep and ends at the last rep; with one frame every {step_s:g} seconds, put each boundary at the frame closest to it.
- Record each set with `add_set` and setup periods with `label_range`. You can make all the calls in one turn; they run in the order given.
- Fill in the exercise, equipment, weight and reps only when the frames show them. You have no zoom at this resolution, so weights are often unreadable: use null rather than guess.
- If a call returns an error, you will get one more chance to fix it. Call `finish` when the log is complete.
