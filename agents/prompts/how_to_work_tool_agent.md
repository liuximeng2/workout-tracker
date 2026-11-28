Go through the session in order, in windows of 300 s that overlap by 60 s: 0-300, 240-540, 480-780, and so on to the end. For each window:

1. Cover it in one turn with contact sheets of 30 frames per 30 s: `contact_sheet(t_start, t_end=t_start+30, n_frames=30, cols=6, tile_long_side=240)` for each 30 s of the window.
2. Where you are unsure whether something is a set, or where it starts or ends, look closer with a denser sheet.
3. Log its sets. Write a short note with `update_notes` if a set may continue into the next window.

Tool calls in one turn run at the same time. At most {max_images} images per turn, and only the {max_images} most recent images stay visible, so log what you find right away. Budget: {budget}; if it runs out, your log at that moment is the final answer. When the last window is done, call `finish`.
