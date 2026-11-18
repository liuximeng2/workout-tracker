# Annotation guidelines (draft)

These rules keep two annotators' labels comparable. When a case isn't covered, pick the closest rule, add a set or segment note, and raise it with the team so it can be added here.

## Activity labels

Every second of the session gets exactly one label.

| Label | Starts | Ends |
|---|---|---|
| **exercising** | at the first visible movement of the first rep | when the last rep finishes (the weight is back at the start position or racked) |
| **setup** | when the equipment is being handled for the next set: picking up dumbbells, loading plates, moving the pin, adjusting the seat | when the first rep starts (→ exercising) or the person walks away (→ rest) |
| **rest** | everything else: resting between sets, walking, phone, water, washroom, stretching | |

- If you're unsure between setup and rest, choose **rest**. Setup is only for actively handling the equipment.
- Re-racking or putting the weight down right after a set is **rest**.
- A pause *inside* a set (e.g. resting at the top of a squat for a few seconds) stays **exercising**.
- Two sets with no rest between them (e.g. going straight into a different exercise) are two separate sets. Press `E` again where the second one starts. Switching arms on a one-arm exercise is **not** a new set (see Reps).

## Reps

- A rep starts at the start of the movement (`A`) and ends when it's back at the start position. With continuous reps, pressing `A` at each new rep closes the previous one.
- Mark the kind: **Full**, **Partial** (clearly shortened range of motion) or **Failed** (started but not completed). **Only Full reps are counted**; partial and failed reps are kept in the file but don't add to the set's rep count.
- One-arm / one-leg exercises count as **1**: one left + one right movement together is one rep, and doing all of one side and then the other is still one set. Mark each left + right pair as a single rep interval.

## Set details

- **Exercise:** the list covers the major gym exercises. If one is missing, type its name and pick "+ Add …"; it's then available to everyone. Use the most specific name the video supports, e.g. *Incline Dumbbell Bench Press* rather than *Bench Press*.
- **Weight, in lb:** for dumbbells, the weight of **one** dumbbell (assume both are the same: a pair of 25s is 25 lb). For a barbell, the total: bar + plates. For a machine or cable, the stack / pin setting.
- **Bar weight (barbell, EZ bar, Smith machine):** also enter the empty bar's weight in the *Bar* field. Use the real bar, not an assumed 45 lb (the bar in `session_01` is 25 lb). The bar's weight usually can't be seen in the video, so barbell sets are scored on the **plates per side**, (total − bar) / 2, which the tool shows under the field.
- **Pneumatic / digital resistance machines** (a screen shows the resistance, no weight stack): enter the number on the screen in its unit, with no conversion (e.g. 21.9 lb on the chest butterfly in `session_01`). One screen for both arms: enter that number. One screen per arm: enter one side, as with dumbbells.
- **Weight only when the video shows it:** enter the weight only if the video lets you work it out: the dumbbell label, the plates, the pin or the display is readable in this set, in the setup before it, or earlier with the same weight kept on since (e.g. the plates were loaded on camera two sets ago and nothing changed). Otherwise tick **Unknown**, even if you know the real weight. Unknown means "can't be told from the video", which is what an agent should answer too. A wrong guess is worse than Unknown.

## Before marking complete

- The checklist is empty.
- Skim the whole session once at 4× to check that no set was missed.
