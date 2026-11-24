"""Data models. Mirrored in frontend/src/types.ts; keep the two in sync."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SegmentLabel = Literal["exercising", "setup", "rest"]
AnnotationStatus = Literal["unannotated", "in_progress", "complete"]
# Only "good" (full) reps are counted; partial and failed reps are kept for reference but not counted.
RepQuality = Literal["good", "partial", "failed"]
WeightUnit = Literal["lb", "kg"]
# Equipment loaded with plates on a bar; these sets also record bar_weight. Mirrors frontend BAR_LOADED.
BAR_LOADED = ("barbell", "ez_bar", "smith_machine")


class ExerciseType(BaseModel):
    id: int
    name: str
    display_name: str


class Taxonomy(BaseModel):
    schema_version: int = 1
    exercise_types: list[ExerciseType] = Field(default_factory=list)


class SetInfo(BaseModel):
    """What was lifted in one exercising segment. Unknown = the video doesn't show it (abstain)."""

    exercise_type: str | None = None
    exercise_type_id: int | None = None
    exercise_unknown: bool = False
    equipment: str = ""
    # In lb. Dumbbells: ONE dumbbell (both assumed equal). Barbell: bar + plates. Machine: stack setting.
    weight: float | None = None
    weight_unit: WeightUnit = "lb"
    weight_unknown: bool = False
    # Bar-loaded equipment only (barbell, EZ bar, Smith machine): the empty bar's weight. The bar's weight
    # usually can't be read from the video, so barbell sets are scored on the plates per side,
    # (weight - bar_weight) / 2, which can.
    bar_weight: float | None = None
    # The video doesn't show the reps well enough to count them (e.g. camera pointed away).
    reps_unknown: bool = False
    notes: str = ""


class Segment(BaseModel):
    """One contiguous piece of the session timeline. Segments tile [0, duration] with no gaps."""

    segment_id: int
    label: SegmentLabel
    start_time: float
    end_time: float
    notes: str = ""
    set: SetInfo | None = None  # only for label == "exercising"


class Repetition(BaseModel):
    """One rep as a time interval. It belongs to the exercising segment containing its midpoint."""

    repetition_id: int
    start_time: float
    end_time: float
    midpoint: float = 0.0
    duration: float = 0.0
    quality: RepQuality = "good"
    notes: str = ""


class SessionAnnotation(BaseModel):
    schema_version: int = 1
    tool_version: str = ""
    session_id: str
    duration_seconds: float = 0.0
    fps: float = 30.0
    annotation_status: AnnotationStatus = "unannotated"
    notes: str = ""
    segments: list[Segment] = Field(default_factory=list)
    repetitions: list[Repetition] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None


class ClipInfo(BaseModel):
    file: str
    session_offset_s: float
    duration_s: float


class SessionSummary(BaseModel):
    session_id: str
    start_utc: str
    duration_seconds: float
    fps: float
    media_url: str
    media_available: bool
    clips: list[ClipInfo]
    annotation_status: AnnotationStatus = "unannotated"
    set_count: int = 0
    rep_count: int = 0
    labeled_until: float = 0.0  # end of the last labeled (non-default) stretch, for progress display


class DatasetResponse(BaseModel):
    dataset_name: str
    sessions: list[SessionSummary]
    exercise_types: list[ExerciseType]


class ValidationIssue(BaseModel):
    level: Literal["error", "warning"]
    code: str
    message: str
    time: float | None = None


class ValidationResult(BaseModel):
    ok: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
