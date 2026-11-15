import type { DatasetResponse, ExerciseType, SessionAnnotation } from "../types";

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const payload = await response.json();
      detail = payload.detail?.message || payload.detail || JSON.stringify(payload);
    } catch {
      /* body was not JSON */
    }
    throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

const enc = encodeURIComponent;
const annotationUrl = (sessionId: string, annotator: string) =>
  `/api/sessions/${enc(sessionId)}/annotations/${enc(annotator)}`;
const jsonInit = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const api = {
  dataset(annotator: string | null): Promise<DatasetResponse> {
    const q = annotator ? `?annotator=${enc(annotator)}` : "";
    return fetch(`/api/dataset${q}`).then((r) => readJson<DatasetResponse>(r));
  },
  annotation(sessionId: string, annotator: string): Promise<SessionAnnotation> {
    return fetch(annotationUrl(sessionId, annotator)).then((r) => readJson<SessionAnnotation>(r));
  },
  save(a: SessionAnnotation): Promise<SessionAnnotation> {
    return fetch(annotationUrl(a.session_id, a.annotator_id), jsonInit("PUT", a)).then((r) =>
      readJson<SessionAnnotation>(r),
    );
  },
  complete(a: SessionAnnotation): Promise<SessionAnnotation> {
    return fetch(`${annotationUrl(a.session_id, a.annotator_id)}/complete`, jsonInit("POST", a)).then((r) =>
      readJson<SessionAnnotation>(r),
    );
  },
  reopen(sessionId: string, annotator: string): Promise<SessionAnnotation> {
    return fetch(`${annotationUrl(sessionId, annotator)}/reopen`, jsonInit("POST")).then((r) =>
      readJson<SessionAnnotation>(r),
    );
  },
  addExerciseType(displayName: string): Promise<ExerciseType> {
    return fetch("/api/exercise-types", jsonInit("POST", { display_name: displayName })).then((r) =>
      readJson<ExerciseType>(r),
    );
  },
};

export function download(url: string) {
  const link = document.createElement("a");
  link.href = url;
  link.download = "";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

export const exportUrls = {
  workoutLog: (sessionId: string, annotator: string) => `${annotationUrl(sessionId, annotator)}/workout_log.json`,
  setsCsv: (annotator: string) => `/api/export/sets.csv?annotator=${enc(annotator)}`,
};
