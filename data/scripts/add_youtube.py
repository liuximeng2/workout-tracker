"""Download YouTube workout videos and add each one as a session in data/sessions.json.

Each video becomes a one-clip session with id `yt_<video id>`. The download goes to
data/raw_youtube/<video id>.mp4 (not in git): video only, at most 1080p, since the
annotator drops audio and makes a 720p proxy anyway. The session entry records the
source URL, title and channel, so the video can be fetched again on another machine.

build_session_manifest.py keeps these entries when it regenerates the glasses sessions.
Run make_proxies.py afterwards to build the playback video.

Usage: python data/scripts/add_youtube.py URL [URL ...]
Needs yt-dlp and ffprobe on PATH (macOS: brew install yt-dlp ffmpeg).
"""

import json
import subprocess
import sys
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = DATA_DIR / "raw_youtube"
SESSIONS_PATH = DATA_DIR / "sessions.json"
FORMAT = "bv*[height<=1080][vcodec^=avc1]/bv*[height<=1080]/bv*"


def info(url: str) -> dict:
    out = subprocess.run(["yt-dlp", "--no-warnings", "--no-playlist", "-j", url],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-select_streams", "v:0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    stream = json.loads(out)["streams"][0]
    num, den = stream["avg_frame_rate"].split("/")
    duration = stream.get("duration") or subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout
    return {
        "duration_s": float(duration),
        "fps": round(int(num) / int(den), 3),
        "width": stream["width"],
        "height": stream["height"],
    }


def main() -> None:
    urls = sys.argv[1:]
    if not urls:
        sys.exit(__doc__)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(SESSIONS_PATH.read_text()) if SESSIONS_PATH.exists() else []

    for url in urls:
        meta = info(url)
        vid = meta["id"]
        if any((s.get("split_from") or {}).get("session_id") == f"yt_{vid}" for s in manifest):
            print(f"skip {vid}: already split into chunks (split_session.py)")
            continue
        out = RAW_DIR / f"{vid}.mp4"
        if not out.exists():
            print(f"downloading {vid}: {meta['title']} ({meta['duration'] / 60:.0f} min) ...")
            subprocess.run(["yt-dlp", "-q", "--progress", "--no-warnings", "--no-playlist", "-f", FORMAT, "--remux-video", "mp4",
                            "-o", str(RAW_DIR / f"{vid}.%(ext)s"), url], check=True)
        clip = {"file": out.name, "path": str(out.relative_to(DATA_DIR)), **probe(out),
                "recorded_at": None, "session_offset_s": 0.0}
        session = {
            "session_id": f"yt_{vid}",
            "source": "youtube",
            "youtube": {
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": meta["title"],
                "channel": meta.get("channel") or meta.get("uploader"),
                "upload_date": meta.get("upload_date"),
            },
            # No recording time is known; the upload date stands in for display and sorting.
            "start_utc": f"{meta['upload_date'][:4]}-{meta['upload_date'][4:6]}-{meta['upload_date'][6:]}T00:00:00+00:00"
            if meta.get("upload_date") else "1970-01-01T00:00:00+00:00",
            "duration_s": round(clip["duration_s"], 3),
            "clips": [clip],
        }
        manifest = [s for s in manifest if s["session_id"] != session["session_id"]] + [session]
        print(f"{session['session_id']}: {session['duration_s'] / 60:.1f} min, "
              f"{clip['width']}x{clip['height']} @ {clip['fps']} fps")

    SESSIONS_PATH.write_text(json.dumps(manifest, indent=2))
    print(f"updated {SESSIONS_PATH}. Next: python3 data/scripts/make_proxies.py")


if __name__ == "__main__":
    main()
