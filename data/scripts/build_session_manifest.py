"""Group raw glasses clips into workout sessions by recording time.

Meta Ray-Ban clips are capped in length, so one gym session is recorded as many
clips. We sort clips by their recording timestamp
(`com.apple.quicktime.creationdate`; `creation_time` is the export time, not the
recording time) and start a new session whenever the gap between clips exceeds
SESSION_GAP_S.

Within a session the clips are stitched back to back: the gaps between clips
were idle time the user chose not to record, so they are dropped. A clip's
offset on the session timeline is the sum of the durations before it.

Output: data/sessions.json. Sessions added by add_youtube.py ("source": "youtube") are kept.

Usage: python data/scripts/build_session_manifest.py [raw_dir] [out_path]
"""

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SESSION_GAP_S = 2 * 60 * 60  # a gap over 2 h means a new session
DATA_DIR = Path(__file__).resolve().parent.parent


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", "-select_streams", "v:0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    info = json.loads(out)
    tags = info["format"].get("tags", {})
    stamp = tags.get("com.apple.quicktime.creationdate") or tags["creation_time"]
    stream = info["streams"][0]
    # avg_frame_rate, not r_frame_rate: some clips report 120 fps but actually
    # contain ~30 fps worth of frames.
    num, den = stream["avg_frame_rate"].split("/")
    return {
        "file": path.name,
        "recorded_at": datetime.fromisoformat(stamp.replace("Z", "+00:00")),
        # Video stream duration, not the container's: the audio track can run up
        # to ~0.6 s longer, and audio is dropped, so the timeline follows the video.
        "duration_s": float(stream["duration"]),
        "fps": round(int(num) / int(den), 3),
        "width": stream["width"],
        "height": stream["height"],
    }


def main() -> None:
    raw_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA_DIR / "raw_recorded_data"
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DATA_DIR / "sessions.json"

    clips = sorted((probe(p) for p in raw_dir.glob("*.MOV")), key=lambda c: c["recorded_at"])

    sessions, current = [], []
    for clip in clips:
        if current:
            prev = current[-1]
            gap = (clip["recorded_at"] - prev["recorded_at"]).total_seconds() - prev["duration_s"]
            if gap > SESSION_GAP_S:
                sessions.append(current)
                current = []
        current.append(clip)
    if current:
        sessions.append(current)

    manifest = []
    for i, group in enumerate(sessions, start=1):
        clips_out, offset = [], 0.0
        for c in group:
            clips_out.append({
                **{k: v for k, v in c.items() if k != "recorded_at"},
                "recorded_at": c["recorded_at"].isoformat(),
                "session_offset_s": round(offset, 3),
            })
            offset += c["duration_s"]
        manifest.append({
            "session_id": f"session_{i:02d}",
            "start_utc": group[0]["recorded_at"].isoformat(),
            "duration_s": round(offset, 3),
            "clips": clips_out,
        })

    if out_path.exists():
        manifest += [s for s in json.loads(out_path.read_text()) if s.get("source") == "youtube"]
    out_path.write_text(json.dumps(manifest, indent=2))
    for s in manifest:
        print(f"{s['session_id']}: {len(s['clips'])} clips, start {s['start_utc']}, "
              f"duration {s['duration_s'] / 60:.1f} min")
        for c in s["clips"]:
            print(f"   +{c['session_offset_s']:7.1f}s  {c['duration_s']:6.1f}s  {c['fps']:>6} fps  {c['file']}")


if __name__ == "__main__":
    main()
