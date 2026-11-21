"""Split a one-clip session (e.g. a long YouTube video) into chunk sessions, keeping its annotation.

Each chunk becomes its own session `<session_id>_p1`, `_p2`, ... that points into the same
source file with a `start_s` trim, so the raw video is never re-cut. Anything outside the
chunks (e.g. a warm-up you don't want to annotate) is dropped.

If the session already has an annotation, its segments and reps are clipped to each chunk and
shifted onto the chunk's timeline (t=0 at the chunk start). The original session is removed
from data/sessions.json and its annotation file is moved to data/annotations/split/.

Times are seconds or [h:]mm:ss(.ff); `end` means the end of the video.

With --trim and a single range, the session is cropped in place and keeps its id.

Usage: python data/scripts/split_session.py [--trim] SESSION_ID START-END [START-END ...]
  e.g. python data/scripts/split_session.py yt_CsV0JXqydQo 12:05.67-37:06.67 37:06.67-end
       python data/scripts/split_session.py --trim yt_CsV0JXqydQo_p2 8:34-end
Then run make_proxies.py.
"""

import json
import sys
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent
SESSIONS_PATH = DATA_DIR / "sessions.json"
ANNOTATIONS_DIR = DATA_DIR / "annotations"


def parse_time(text: str, end: float) -> float:
    if text == "end":
        return end
    seconds = 0.0
    for part in text.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def clip_annotation(annotation: dict, sid: str, start: float, stop: float) -> dict:
    segments = []
    for seg in sorted(annotation["segments"], key=lambda s: s["start_time"]):
        a, b = max(seg["start_time"], start), min(seg["end_time"], stop)
        if b - a > 1e-6:
            segments.append({**seg, "segment_id": len(segments) + 1,
                             "start_time": round(a - start, 3), "end_time": round(b - start, 3)})
    reps = []
    for rep in sorted(annotation["repetitions"], key=lambda r: r["start_time"]):
        if rep["start_time"] >= start and rep["end_time"] <= stop:
            s, e = rep["start_time"] - start, rep["end_time"] - start
            reps.append({**rep, "repetition_id": len(reps) + 1, "start_time": round(s, 3),
                         "end_time": round(e, 3), "midpoint": round((s + e) / 2, 3)})
    work = bool(reps or any(s["label"] != "rest" for s in segments))
    status = annotation["annotation_status"] if work else "unannotated"
    if status == "complete":
        status = "in_progress"  # a chunk of a finished session still needs a look at its edges
    return {**annotation, "session_id": sid, "duration_seconds": round(stop - start, 3),
            "annotation_status": status, "segments": segments, "repetitions": reps}


def main() -> None:
    trim = "--trim" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--trim"]
    if len(args) < 2 or (trim and len(args) != 2):
        sys.exit(__doc__)
    sid, ranges = args[0], args[1:]
    manifest = json.loads(SESSIONS_PATH.read_text())
    session = next((s for s in manifest if s["session_id"] == sid), None)
    if session is None:
        sys.exit(f"unknown session {sid}")
    if len(session["clips"]) != 1:
        sys.exit("only one-clip sessions can be split")
    clip = session["clips"][0]
    base = clip.get("start_s", 0.0)
    # Chunks always point back at the original, unsplit session, in its own time.
    root = session.get("split_from") or {"session_id": sid, "start_s": 0.0}
    total = session["duration_s"]

    ann_path = ANNOTATIONS_DIR / f"{sid}.json"
    annotation = json.loads(ann_path.read_text()) if ann_path.exists() else None

    chunks = []
    for i, text in enumerate(ranges, start=1):
        a, b = (parse_time(t, total) for t in text.split("-", 1))
        if not 0 <= a < b <= total + 1e-6:
            sys.exit(f"bad range {text} (session is {total:.2f}s)")
        b = min(b, total)
        chunk_id = sid if trim else f"{sid}_p{i}"
        chunks.append({
            **session,
            "session_id": chunk_id,
            "split_from": {"session_id": root["session_id"], "start_s": round(root["start_s"] + a, 3),
                           "end_s": round(root["start_s"] + b, 3)},
            "duration_s": round(b - a, 3),
            "clips": [{**clip, "start_s": round(base + a, 3), "duration_s": round(b - a, 3), "session_offset_s": 0.0}],
        })
        if annotation:
            out = clip_annotation(annotation, chunk_id, a, b)
            (ANNOTATIONS_DIR / f"{chunk_id}.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
            print(f"{chunk_id}: {a:.2f}-{b:.2f}s ({(b - a) / 60:.1f} min), "
                  f"{len(out['segments'])} segments, {len(out['repetitions'])} reps, {out['annotation_status']}")
        else:
            print(f"{chunk_id}: {a:.2f}-{b:.2f}s ({(b - a) / 60:.1f} min)")

    i = manifest.index(session)
    manifest[i:i + 1] = chunks
    SESSIONS_PATH.write_text(json.dumps(manifest, indent=2))
    if annotation:
        backup = ANNOTATIONS_DIR / "split" / (f"{sid}.before-trim.json" if trim else ann_path.name)
        backup.parent.mkdir(exist_ok=True)
        if trim:
            backup.write_text(json.dumps(annotation, indent=2, ensure_ascii=False))
        else:
            ann_path.rename(backup)
        print(f"saved the original annotation to {backup}")
    print("Next: python3 data/scripts/make_proxies.py")


if __name__ == "__main__":
    main()
