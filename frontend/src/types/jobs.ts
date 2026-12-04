/**
 * Types for the vacancy-search feature (the "Vacantes" tab).
 *
 * The contract mirrors `backend/schemas/job_models.py`: the backend
 * derives the modality, the language and the deterministic pre-score, and
 * the frontend only renders what it receives. Nothing here is invented on
 * the client — the only client-side values are the filters the user picks.
 */

/** Language filter of the search: "any" keeps every posting. */
export type JobLanguageFilter = 'any' | 'es' | 'en';

/** Work-modality filter of the search. */
export type JobModalityFilter = 'any' | 'remote' | 'onsite' | 'hybrid';

/** Ordering of the result list. */
export type JobSortOrder = 'recent' | 'match';

/** Identifier of the freshness window offered in the UI. */
export type JobFreshnessId = 'any' | 'hour' | 'day' | 'week';

/** One freshness window: the label shown and the backend counterpart. */
export type JobFreshnessOption = {
  id: JobFreshnessId;
  label: string;
  /** Seconds window sent as `freshness_seconds`; null means "no filter". */
  seconds: number | null;
};

/** The freshness windows the UI offers (spec S9). */
export const JOB_FRESHNESS_OPTIONS: JobFreshnessOption[] = [
  { id: 'any', label: 'Cualquier fecha', seconds: null },
  { id: 'hour', label: 'Última hora', seconds: 3600 },
  { id: 'day', label: 'Últimas 24 horas', seconds: 86400 },
  { id: 'week', label: 'Última semana', seconds: 604800 },
];

/** The language filters the UI offers (spec S5). */
export const JOB_LANGUAGE_OPTIONS: { id: JobLanguageFilter; label: string }[] = [
  { id: 'any', label: 'Cualquier idioma' },
  { id: 'es', label: 'Español' },
  { id: 'en', label: 'Inglés' },
];

/** The modality filters the UI offers (spec S9). */
export const JOB_MODALITY_OPTIONS: { id: JobModalityFilter; label: string }[] = [
  { id: 'any', label: 'Cualquier modalidad' },
  { id: 'remote', label: 'Remoto' },
  { id: 'onsite', label: 'Presencial' },
  { id: 'hybrid', label: 'Híbrido' },
];

/** The orderings the UI offers (spec S10). */
export const JOB_SORT_OPTIONS: { id: JobSortOrder; label: string }[] = [
  { id: 'recent', label: 'Más recientes primero' },
  { id: 'match', label: 'Mayor match primero' },
];

/** Human-readable label of the modality the backend detected. */
export const JOB_MODALITY_LABELS: Record<string, string> = {
  remote: 'Remoto',
  onsite: 'Presencial',
  hybrid: 'Híbrido',
  unknown: 'Modalidad no indicada',
};

/** Human-readable label of the language the backend detected. */
export const JOB_LANGUAGE_LABELS: Record<string, string> = {
  es: 'Español',
  en: 'Inglés',
  unknown: 'Idioma no indicado',
};

/** Human-readable label of the English level the deep match reports. */
export const JOB_ENGLISH_LEVEL_LABELS: Record<string, string> = {
  none: 'No exige inglés',
  b1: 'Inglés B1',
  b2: 'Inglés B2',
  c1: 'Inglés C1',
  c2: 'Inglés C2',
  unknown: 'No informa el nivel de inglés',
};

/**
 * Deterministic pre-score of one posting against the uploaded CV.
 *
 * It is a ranking hint (keyword overlap), not a judgement: the deep
 * match is what explains the fit.
 */
export type JobPrescore = {
  score: number;
  matched_keywords: string[];
  missing_keywords: string[];
};

/** One posting, as the API exposes it. */
export type JobPosting = {
  id: string;
  title: string;
  company: string;
  location: string;
  url: string;
  source: string;
  /** Relative age as the provider wrote it ("Hace 4 minutos"). */
  age_text: string | null;
  posted_at: string | null;
  modality: string;
  language: string;
  description: string | null;
  criteria: Record<string, string>;
  applicants_text: string | null;
  prescore: JobPrescore | null;
};

/** How the result was obtained, so the UI can be honest about it. */
export type JobSearchMeta = {
  source: string;
  cached: boolean;
  /** True when the answer comes from an expired cache entry. */
  stale: boolean;
  count: number;
};

/** Answer of `POST /api/jobs/search`. */
export type JobSearchResponse = {
  postings: JobPosting[];
  meta: JobSearchMeta;
};

/** Body of `POST /api/jobs/search`. */
export type JobSearchRequest = {
  keywords: string;
  location?: string;
  freshness_seconds?: number;
  start?: number;
  language?: JobLanguageFilter;
  modality?: JobModalityFilter;
  cv_id?: string;
  sort?: JobSortOrder;
};

/** Answer of `POST /api/jobs/cv`. */
export type CvUploadResponse = {
  cv_id: string;
  characters: number;
  language: string;
};

/** Answer of `POST /api/jobs/match`: the deep match of one posting. */
export type JobMatch = {
  job_id: string;
  score: number;
  summary: string;
  strengths: string[];
  gaps: string[];
  english_level_required: string;
  recommendation: string;
};
