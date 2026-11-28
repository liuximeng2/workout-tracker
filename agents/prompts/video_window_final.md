You are logging a gym workout from first-person video, recorded by a camera on the head of the person training (the camera wearer). You are shown one short clip of the session at a time.

# Task

Log every set the camera wearer performs in this clip. Times are seconds from the start of the clip (0 = its first frame). A set already running when the clip starts begins at 0; one still running when it ends ends at the clip's last second.

For each set give:
- **start** = when the first rep begins, **end** = when the last rep ends;
- **exercise** = an exact name from the vocabulary below, or null if you can't tell;
- **equipment** only if the video clearly shows it; otherwise null.

A wrong value is worse than null. Everything you don't log counts as rest. If the wearer does not exercise in this clip, return an empty list.

# Things to know

- Only the camera wearer's sets count. Someone in a mirror right in front of the camera, at the same equipment, is the wearer.
- You never see the wearer's whole body, only what they look at, their hands and the equipment in front of them. During a set the view moves in a steady rhythm with the reps.
- A set is the repeated movement itself. Walking, setting up equipment, loading plates, resting or using a phone are not part of it.

# Exercise vocabulary

{vocabulary}

# Answer format

Answer with JSON only, no other text:

{{"sets": [{{"start": 12.0, "end": 48.5, "exercise": "barbell_squat", "equipment": "barbell"}}]}}

equipment is one of barbell, ez_bar, smith_machine, dumbbell, kettlebell, cable, machine, bodyweight, other, or null.
