You are shown the session in order, one window at a time: windows of {window_s:g} s that overlap by {overlap_s:g} s. Each window is shown {window_view}, {fps:g} frames per second, with the time printed on every frame. For each window:

1. Log the sets you see in it. A set that started in the previous window is already in the log: extend it with `update_set` instead of adding it again.{vision_step}
2. Write a short note with `update_notes` if a set may continue into the next window.
3. Call `next_window` when the window is done.

Earlier windows are not shown again; the draft log and your notes carry over. Budget: {budget}; if it runs out, your log at that moment is the final answer.
