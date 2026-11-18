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
const annotationUrl = (sessionId: string) => `/api/sessions/${enc(sessionId)}/annotation`;
const jsonInit = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const api = {
  dataset(): Promise<DatasetResponse> {
    return fetch("/api/dataset").then((r) => readJson<DatasetResponse>(r));
  },
  annotation(sessionId: string): Promise<SessionAnnotation> {
    return fetch(annotationUrl(sessionId)).then((r) => readJson<SessionAnnotation>(r));
  },
  save(a: SessionAnnotation): Promise<SessionAnnotation> {
    return fetch(annotationUrl(a.session_id), jsonInit("PUT", a)).then((r) =>
      readJson<SessionAnnotation>(r),
    );
  },
  complete(a: SessionAnnotation): Promise<SessionAnnotation> {
    return fetch(`${annotationUrl(a.session_id)}/complete`, jsonInit("POST", a)).then((r) =>
      readJson<SessionAnnotation>(r),
    );
  },
  reopen(sessionId: string): Promise<SessionAnnotation> {
    return fetch(`${annotationUrl(sessionId)}/reopen`, jsonInit("POST")).then((r) =>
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
  workoutLog: (sessionId: string) => `${annotationUrl(sessionId)}/workout_log.json`,
  setsCsv: () => "/api/export/sets.csv",
};
