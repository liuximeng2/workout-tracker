"""Make one stitched, lightweight playback video per session for the annotator.

The raw clips are HEVC at up to 120 fps and ~2K, which browsers play and scrub
poorly. For each session in data/sessions.json this concatenates the clips in
order into a single H.264, 720x960 (960x720 for landscape sources), 30 fps, silent MP4 with a keyframe every
0.5 s, so seeking is fast.

Time t in the proxy == time t on the stitched session timeline. Frames are
resampled to 30 fps *after* concatenation, so per-clip rounding doesn't build
up across clips.

Usage: python data/scripts/make_proxies.py [sessions.json] [raw_dir] [out_dir] [--force]
"""

import json
import subprocess
import sys
from pathlib import Path

W, H, FPS = 720, 960, 30
DATA_DIR = Path(__file__).resolve().parent.parent


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv
    manifest_path = Path(args[0]) if len(args) > 0 else DATA_DIR / "sessions.json"
    raw_dir = Path(args[1]) if len(args) > 1 else DATA_DIR / "raw_recorded_data"
    out_dir = Path(args[2]) if len(args) > 2 else DATA_DIR / "proxies"
    out_dir.mkdir(parents=True, exist_ok=True)

    for session in json.loads(manifest_path.read_text()):
        out = out_dir / f"{session['session_id']}.mp4"
        if out.exists() and not force:
            print(f"skip {out} (exists; use --force to rebuild)")
            continue

        first = session["clips"][0]
        w, h = (W, H) if first["height"] >= first["width"] else (H, W)
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-stats", "-y"]
        for clip in session["clips"]:
            # YouTube clips carry their own path (relative to data/); glasses clips live in raw_dir.
            src = DATA_DIR / clip["path"] if "path" in clip else raw_dir / clip["file"]
            if "start_s" in clip:  # a chunk of a longer source (split_session.py); input seeking is frame-accurate when re-encoding
                cmd += ["-ss", str(clip["start_s"]), "-t", str(clip["duration_s"])]
            cmd += ["-i", str(src)]
        n = len(session["clips"])
        chains = [
            f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,settb=AVTB[v{i}]"
            for i in range(n)
        ]
        concat = "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,fps={FPS}[out]"
        cmd += [
            "-filter_complex", ";".join(chains + [concat]),
            "-map", "[out]", "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-g", str(FPS // 2), "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(out),
        ]
        print(f"building {out} from {n} clips ...")
        subprocess.run(cmd, check=True)

        got = float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
            capture_output=True, text=True, check=True).stdout)
        print(f"  {out}: {got:.2f}s (manifest {session['duration_s']:.2f}s, "
              f"diff {got - session['duration_s']:+.2f}s)")


if __name__ == "__main__":
    main()
