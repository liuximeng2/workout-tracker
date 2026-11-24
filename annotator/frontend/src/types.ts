// Mirrors backend/app/models.py; keep the two in sync.

export type SegmentLabel = "exercising" | "setup" | "rest";
export type AnnotationStatus = "unannotated" | "in_progress" | "complete";
// Only "good" (full) reps are counted; partial and failed reps are kept but not counted.
export type RepQuality = "good" | "partial" | "failed";
export type WeightUnit = "lb" | "kg";

export interface ExerciseType {
  id: number;
  name: string;
  display_name: string;
}

export interface SetInfo {
  exercise_type: string | null;
  exercise_type_id: number | null;
  exercise_unknown: boolean;
  equipment: string;
  weight: number | null; // lb; dumbbells: ONE dumbbell
  weight_unit: WeightUnit;
  weight_unknown: boolean;
  // Bar-loaded equipment only: the empty bar's weight. Barbell sets are scored on plates per side.
  bar_weight?: number | null;
  // The video doesn't show the reps well enough to count them (e.g. camera pointed away).
  reps_unknown?: boolean;
  notes: string;
}

export interface Segment {
  segment_id: number;
  label: SegmentLabel;
  start_time: number;
  end_time: number;
  notes: string;
  set: SetInfo | null;
}

export interface Repetition {
  repetition_id: number;
  start_time: number;
  end_time: number;
  midpoint: number;
  duration: number;
  quality: RepQuality;
  notes: string;
}

export interface SessionAnnotation {
  schema_version: number;
  tool_version: string;
  session_id: string;
  duration_seconds: number;
  fps: number;
  annotation_status: AnnotationStatus;
  notes: string;
  segments: Segment[];
  repetitions: Repetition[];
  created_at: string | null;
  updated_at: string | null;
}

export interface ClipInfo {
  file: string;
  session_offset_s: number;
  duration_s: number;
}

export interface SessionSummary {
  session_id: string;
  start_utc: string;
  duration_seconds: number;
  fps: number;
  media_url: string;
  media_available: boolean;
  clips: ClipInfo[];
  annotation_status: AnnotationStatus;
  set_count: number;
  rep_count: number;
  labeled_until: number;
}

export interface DatasetResponse {
  dataset_name: string;
  sessions: SessionSummary[];
  exercise_types: ExerciseType[];
}

export interface ValidationIssue {
  level: "error" | "warning";
  code: string;
  message: string;
  time: number | null;
}

export interface ValidationResult {
  ok: boolean;
  issues: ValidationIssue[];
}
