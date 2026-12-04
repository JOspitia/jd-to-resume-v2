/**
 * jobsApi — client of the vacancy-search endpoints.
 *
 * Every call goes through the same helpers the rest of the app uses
 * (`apiUrl` for the base URL, `fetchWithTimeout` for the abort
 * controller), so there is no second copy of the base-URL logic and no
 * second timeout policy.
 *
 * The endpoints are:
 *   * `POST /api/jobs/cv`     — upload the CV (multipart PDF).
 *   * `POST /api/jobs/search` — search postings (JSON body).
 *   * `GET  /api/jobs/{id}`   — the full posting.
 *   * `POST /api/jobs/match`  — the deep match of one posting.
 *   * `GET  /api/jobs/saved-searches` — the saved searches and their new counts.
 *   * `POST /api/jobs/saved-searches` — save the current search.
 *   * `DELETE /api/jobs/saved-searches/{id}` — forget a saved search.
 *   * `POST /api/jobs/saved-searches/{id}/poll` — poll one search now.
 *   * `GET  /api/jobs/saved-searches/{id}/new` — what the last poll found.
 *
 * Errors are never swallowed: a failed call rejects with a
 * `JobsApiError` that carries the HTTP status and the server's own
 * message, so the UI can tell a throttled provider (503) from an expired
 * CV (404) from an invalid request (422) from a poll that arrived too
 * soon (429).
 */

import { apiUrl, fetchWithTimeout } from './api';
import type {
  CvUploadResponse,
  JobMatch,
  JobPosting,
  JobSearchRequest,
  JobSearchResponse,
  SavedSearchCreateRequest,
  SavedSearchDeleteResponse,
  SavedSearchListResponse,
  SavedSearchNewResponse,
  SavedSearchPollResponse,
  SavedSearchResponse,
} from '../types/jobs';

/**
 * Ceiling of the calls that talk to a provider (search + detail + upload).
 *
 * It has to stay above the worst case of the whole provider chain. A
 * provider has a wall-clock budget of 20 s (a 15 s request timeout plus
 * at most one 2 s retry), and the default chain has two providers, so
 * the chain can take about 40 s before it answers with the real cause
 * (or with the stale cache entry). The client must wait longer than
 * that, otherwise the browser gives up while the backend is still
 * working and the user sees a "timeout" instead of the real answer.
 */
const JOB_TIMEOUT_MS = 75_000;

/**
 * Ceiling of the deep match: it is one LLM round-trip, the same order of
 * magnitude as the generation pipeline, so it gets the longer budget.
 */
const MATCH_TIMEOUT_MS = 120_000;

/**
 * A failed call to the jobs API.
 *
 * `status` is the HTTP status (0 when the request never reached the
 * server) and `detail` is the server's own explanation, which is kept
 * verbatim so the UI can show it instead of hiding it.
 */
export class JobsApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string, message: string) {
    super(message);
    this.name = 'JobsApiError';
    this.status = status;
    this.detail = detail;
  }
}

/**
 * Pulls the human-readable message out of the backend's error envelope.
 *
 * FastAPI answers with `detail` as a string, as a list of validation
 * errors, or (for the app's own errors) as an object with an `error`
 * key, so every shape has to be handled.
 */
function extractDetail(payload: unknown): string {
  if (!payload || typeof payload !== 'object') return '';
  const record = payload as Record<string, unknown>;
  const detail = record.detail;

  if (typeof detail === 'string' && detail.trim()) return detail.trim();

  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === 'object') {
          const msg = (item as { msg?: unknown }).msg;
          if (typeof msg === 'string') return msg.trim();
        }
        return '';
      })
      .filter(Boolean)
      .join('; ');
  }

  if (detail && typeof detail === 'object') {
    const error = (detail as { error?: unknown }).error;
    if (typeof error === 'string' && error.trim()) return error.trim();
  }

  if (typeof record.error === 'string' && record.error.trim()) {
    return record.error.trim();
  }

  return '';
}

/**
 * Performs one JSON request against the jobs API.
 *
 * A non-2xx answer rejects with a `JobsApiError`; a transport failure
 * rejects with status 0 so the caller can tell "the server said no" from
 * "we never reached the server".
 */
async function request<T>(
  path: string,
  init: RequestInit,
  timeoutMs: number,
  fallbackMessage: string,
): Promise<T> {
  let response: Response;
  try {
    response = await fetchWithTimeout(apiUrl(path), init, timeoutMs);
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new JobsApiError(
        0,
        'timeout',
        'La solicitud tardó demasiado y se canceló.',
      );
    }
    throw new JobsApiError(
      0,
      'network',
      'No se pudo conectar con el servidor.',
    );
  }

  if (!response.ok) {
    let detail = '';
    try {
      detail = extractDetail(await response.json());
    } catch {
      detail = '';
    }
    throw new JobsApiError(response.status, detail, fallbackMessage);
  }

  return (await response.json()) as T;
}

/**
 * Uploads the CV the postings are matched against.
 *
 * The answer holds the `cv_id` handle: the backend keeps the extracted
 * text in memory (with a TTL) and never stores the PDF itself.
 */
export async function uploadCv(file: File): Promise<CvUploadResponse> {
  const formData = new FormData();
  formData.append('file', file, file.name);
  return request<CvUploadResponse>(
    '/api/jobs/cv',
    { method: 'POST', body: formData },
    JOB_TIMEOUT_MS,
    'No pudimos subir tu CV.',
  );
}

/** Searches postings with the filters the user picked. */
export async function searchJobs(
  payload: JobSearchRequest,
): Promise<JobSearchResponse> {
  return request<JobSearchResponse>(
    '/api/jobs/search',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    JOB_TIMEOUT_MS,
    'No pudimos buscar vacantes.',
  );
}

/** Loads the full posting (description, criteria, applicants). */
export async function getJob(jobId: string): Promise<JobPosting> {
  return request<JobPosting>(
    `/api/jobs/${encodeURIComponent(jobId)}`,
    { method: 'GET' },
    JOB_TIMEOUT_MS,
    'No pudimos cargar la vacante.',
  );
}

/** Runs the deep match of one posting against the uploaded CV. */
export async function matchJob(cvId: string, jobId: string): Promise<JobMatch> {
  return request<JobMatch>(
    '/api/jobs/match',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cv_id: cvId, job_id: jobId }),
    },
    MATCH_TIMEOUT_MS,
    'No pudimos calcular el match.',
  );
}

/** Lists the saved searches with how many new postings each one has. */
export async function listSavedSearches(): Promise<SavedSearchListResponse> {
  return request<SavedSearchListResponse>(
    '/api/jobs/saved-searches',
    { method: 'GET' },
    JOB_TIMEOUT_MS,
    'No pudimos cargar tus búsquedas guardadas.',
  );
}

/** Saves the current search under a name. */
export async function createSavedSearch(
  payload: SavedSearchCreateRequest,
): Promise<SavedSearchResponse> {
  return request<SavedSearchResponse>(
    '/api/jobs/saved-searches',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    JOB_TIMEOUT_MS,
    'No pudimos guardar la búsqueda.',
  );
}

/** Forgets a saved search. */
export async function deleteSavedSearch(
  savedSearchId: string,
): Promise<SavedSearchDeleteResponse> {
  return request<SavedSearchDeleteResponse>(
    `/api/jobs/saved-searches/${encodeURIComponent(savedSearchId)}`,
    { method: 'DELETE' },
    JOB_TIMEOUT_MS,
    'No pudimos borrar la búsqueda guardada.',
  );
}

/**
 * Polls one saved search now.
 *
 * The backend refuses it with 429 when the search was polled too
 * recently: the provider limits per IP and the polling is what drains
 * that budget fastest.
 */
export async function pollSavedSearch(
  savedSearchId: string,
): Promise<SavedSearchPollResponse> {
  return request<SavedSearchPollResponse>(
    `/api/jobs/saved-searches/${encodeURIComponent(savedSearchId)}/poll`,
    { method: 'POST' },
    JOB_TIMEOUT_MS,
    'No pudimos buscar vacantes nuevas.',
  );
}

/** Reads the postings the last poll of a saved search found. */
export async function getSavedSearchNewPostings(
  savedSearchId: string,
): Promise<SavedSearchNewResponse> {
  return request<SavedSearchNewResponse>(
    `/api/jobs/saved-searches/${encodeURIComponent(savedSearchId)}/new`,
    { method: 'GET' },
    JOB_TIMEOUT_MS,
    'No pudimos cargar las vacantes nuevas.',
  );
}

/**
 * Builds the job-description text the generation flow expects out of a
 * posting.
 *
 * This is the bridge between the two flows (spec S11): the vacancy the
 * user picked travels to `/api/generate` as the very same `jd` string the
 * user would have pasted by hand, so the generation contract does not
 * change at all.
 */
export function buildGenerationJobDescription(posting: JobPosting): string {
  const lines: string[] = [];

  lines.push(`Puesto: ${posting.title}`);
  lines.push(`Empresa: ${posting.company || 'No indicada'}`);
  lines.push(`Ubicación: ${posting.location || 'No indicada'}`);
  lines.push(`Modalidad: ${posting.modality || 'No indicada'}`);
  lines.push(`Idioma de la oferta: ${posting.language || 'No indicado'}`);

  const criteria = Object.entries(posting.criteria ?? {});
  if (criteria.length > 0) {
    lines.push('');
    lines.push('Criterios de la oferta:');
    for (const [name, value] of criteria) {
      lines.push(`- ${name}: ${value}`);
    }
  }

  if (posting.description && posting.description.trim()) {
    lines.push('');
    lines.push('Descripción de la oferta:');
    lines.push(posting.description.trim());
  }

  return lines.join('\n');
}
