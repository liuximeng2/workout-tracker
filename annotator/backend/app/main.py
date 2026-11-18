from __future__ import annotations

import json

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response

from .config import DATASET_NAME, NAME_RE, PROXY_DIR, SESSIONS_PATH, TOOL_VERSION, ensure_data_dirs
from .models import (
    ClipInfo,
    DatasetResponse,
    ExerciseType,
    SessionAnnotation,
    SessionSummary,
    Taxonomy,
    ValidationResult,
)
from .storage import JsonFileStore, empty_annotation, sets_to_csv, sets_with_reps, to_workout_log
from .validation import validate_annotation

ensure_data_dirs()
store = JsonFileStore()
app = FastAPI(title="Workout Annotator", version=TOOL_VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5180", "http://localhost:5180"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- helpers ------------------------------------------------------------------------------


def _manifest() -> dict[str, dict]:
    if not SESSIONS_PATH.exists():
        raise HTTPException(
            status_code=500,
            detail="data/sessions.json is missing. Run: python3 data/scripts/build_session_manifest.py",
        )
    return {s["session_id"]: s for s in json.loads(SESSIONS_PATH.read_text())}


def _session(session_id: str) -> dict:
    session = _manifest().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Unknown session {session_id}")
    return session


def _check_id(session_id: str) -> str:
    if not NAME_RE.match(session_id):
        raise HTTPException(status_code=400, detail="Invalid session id: use 1–64 letters, digits, _ or -")
    return session_id


def _load_or_empty(session_id: str) -> SessionAnnotation:
    session = _session(session_id)
    stored = store.load(session_id)
    if stored:
        # The manifest is the source of truth for the timeline length.
        return stored.model_copy(update={"duration_seconds": session["duration_s"]})
    return empty_annotation(session_id, session["duration_s"], 30.0)


def _summary(session: dict) -> SessionSummary:
    sid = session["session_id"]
    summary = SessionSummary(
        session_id=sid,
        start_utc=session["start_utc"],
        duration_seconds=session["duration_s"],
        fps=30.0,
        media_url=f"/media/{sid}.mp4",
        media_available=(PROXY_DIR / f"{sid}.mp4").exists(),
        clips=[ClipInfo(file=c["file"], session_offset_s=c["session_offset_s"], duration_s=c["duration_s"]) for c in session["clips"]],
    )
    annotation = store.load(sid)
    if annotation:
        sets = sets_with_reps(annotation)
        labeled = [s.end_time for s in annotation.segments if s.label != "rest"]
        summary.annotation_status = annotation.annotation_status
        summary.set_count = len(sets)
        summary.rep_count = sum(1 for _, reps in sets for r in reps if r.quality == "good")
        summary.labeled_until = max(labeled, default=0.0)
    return summary


# ---- dataset + annotations -----------------------------------------------------------------


@app.get("/api/dataset", response_model=DatasetResponse)
def get_dataset() -> DatasetResponse:
    return DatasetResponse(
        dataset_name=DATASET_NAME,
        sessions=[_summary(s) for s in _manifest().values()],
        exercise_types=store.load_taxonomy().exercise_types,
    )


@app.get("/api/sessions/{session_id}/annotation", response_model=SessionAnnotation)
def get_annotation(session_id: str) -> SessionAnnotation:
    return _load_or_empty(_check_id(session_id))


@app.put("/api/sessions/{session_id}/annotation", response_model=SessionAnnotation)
def put_annotation(session_id: str, annotation: SessionAnnotation) -> SessionAnnotation:
    _check_id(session_id)
    if annotation.session_id != session_id:
        raise HTTPException(status_code=400, detail="session_id mismatch")
    session = _session(session_id)
    return store.save(annotation.model_copy(update={"duration_seconds": session["duration_s"]}))


@app.post("/api/sessions/{session_id}/annotation/validate", response_model=ValidationResult)
def validate(session_id: str, annotation: SessionAnnotation) -> ValidationResult:
    return validate_annotation(annotation)


@app.post("/api/sessions/{session_id}/annotation/complete", response_model=SessionAnnotation)
def complete(session_id: str, annotation: SessionAnnotation) -> SessionAnnotation:
    saved = put_annotation(session_id, annotation)
    result = validate_annotation(saved)
    if not result.ok:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Fix the errors in the checklist before marking complete.",
                "issues": [i.model_dump() for i in result.issues],
            },
        )
    return store.save(saved.model_copy(update={"annotation_status": "complete"}))


@app.post("/api/sessions/{session_id}/annotation/reopen", response_model=SessionAnnotation)
def reopen(session_id: str) -> SessionAnnotation:
    current = _load_or_empty(_check_id(session_id))
    return store.save(current.model_copy(update={"annotation_status": "in_progress"}))


# ---- taxonomy ------------------------------------------------------------------------------


@app.get("/api/exercise-types", response_model=Taxonomy)
def get_taxonomy() -> Taxonomy:
    return store.load_taxonomy()


@app.post("/api/exercise-types", response_model=ExerciseType)
def add_exercise_type(payload: dict[str, str]) -> ExerciseType:
    display_name = (payload.get("display_name") or "").strip()
    if not display_name or len(display_name) > 80:
        raise HTTPException(status_code=400, detail="display_name is required (max 80 characters)")
    return store.add_exercise_type(display_name)


# ---- exports -------------------------------------------------------------------------------


def _download(body: str, filename: str, media_type: str) -> Response:
    return Response(content=body, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/sessions/{session_id}/annotation/workout_log.json")
def export_workout_log(session_id: str) -> Response:
    annotation = _load_or_empty(_check_id(session_id))
    return _download(json.dumps(to_workout_log(annotation), indent=2),
                     f"{session_id}.workout_log.json", "application/json")


@app.get("/api/export/sets.csv")
def export_sets_csv() -> PlainTextResponse:
    annotations = [a for sid in _manifest() if (a := store.load(sid))]
    return _download(sets_to_csv(annotations), "sets.csv", "text/csv")


# ---- media ---------------------------------------------------------------------------------


@app.get("/media/{filename}")
def get_media(filename: str) -> FileResponse:
    if not filename.endswith(".mp4") or not NAME_RE.match(filename[:-4]):
        raise HTTPException(status_code=400, detail="Invalid filename")
    path = PROXY_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Video missing. Run: python3 data/scripts/make_proxies.py")
    return FileResponse(path, media_type="video/mp4")  # supports HTTP Range, needed for seeking
