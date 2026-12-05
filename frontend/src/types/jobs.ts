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

/**
 * Identifier of the freshness window offered in the UI.
 *
 * The windows are the buckets the job boards publish (24 h, 7 days,
 * 30 days), not arbitrary minute counts: the backend rounds a request up
 * to the smallest bucket that covers it, so offering "the last hour"
 * would only be a label the backend does not honour.
 */
export type JobFreshnessId = 'any' | 'day' | 'threeDays' | 'week' | 'month';

/** One freshness window: the label shown and the backend counterpart. */
export type JobFreshnessOption = {
  id: JobFreshnessId;
  label: string;
  /** Seconds window sent as `freshness_seconds`; null means "no filter". */
  seconds: number | null;
};

/**
 * The freshness windows the UI offers (spec S9).
 *
 * They are the buckets the boards publish, so what the UI says is what
 * the backend asks for: 24 hours, 3 days, 7 days and 30 days.
 */
export const JOB_FRESHNESS_OPTIONS: JobFreshnessOption[] = [
  { id: 'any', label: 'Cualquier fecha', seconds: null },
  { id: 'day', label: 'Últimas 24 horas', seconds: 86400 },
  { id: 'threeDays', label: 'Últimos 3 días', seconds: 259200 },
  { id: 'week', label: 'Última semana', seconds: 604800 },
  { id: 'month', label: 'Último mes', seconds: 2592000 },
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

/**
 * How many postings each source contributes to the page.
 *
 * Ten was too short: a common role yields dozens of postings and the
 * good matches were cut off at the end of the list.
 */
export type JobPerProviderLimit = 10 | 25 | 50;

/** The default number of postings per source. */
export const JOB_DEFAULT_PER_PROVIDER_LIMIT: JobPerProviderLimit = 50;

/** The limits the UI offers (one posting count per source). */
export const JOB_PER_PROVIDER_LIMIT_OPTIONS: {
  id: JobPerProviderLimit;
  label: string;
}[] = [
  { id: 10, label: '10 por fuente' },
  { id: 25, label: '25 por fuente' },
  { id: 50, label: '50 por fuente' },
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
 * It is a ranking hint, not a judgement: it measures the requirements
 * of the posting (the technologies and the concrete skills of its title,
 * of its criteria and of its description) that the CV covers. The deep
 * match is what explains the fit.
 *
 * `matched_keywords` are the requirements the CV covers and
 * `missing_keywords` the ones it lacks: they are requirements, never
 * the words of the title.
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

/** How many postings one source contributed to the answer. */
export type JobSourceCount = {
  source: string;
  count: number;
};

/** Why one source did not answer the search. */
export type JobSourceFailure = {
  source: string;
  /** The reason the source gave (a throttle, a broken request). */
  reason: string;
};

/**
 * How the result was obtained, so the UI can be honest about it.
 *
 * `sources` and `failures` are optional: they are additive on the
 * backend, and a client that talks to an older server simply does not
 * show the breakdown.
 */
export type JobSearchMeta = {
  source: string;
  cached: boolean;
  /** True when the answer comes from an expired cache entry. */
  stale: boolean;
  count: number;
  /** Every source that answered and how many postings it contributed. */
  sources?: JobSourceCount[];
  /** The sources that did not answer, and why they did not. */
  failures?: JobSourceFailure[];
};

/** Answer of `POST /api/jobs/search`. */
export type JobSearchResponse = {
  postings: JobPosting[];
  meta: JobSearchMeta;
};

/** Body of `POST /api/jobs/search`. */
export type JobSearchRequest = {
  keywords?: string;
  location?: string;
  freshness_seconds?: number;
  start?: number;
  language?: JobLanguageFilter;
  modality?: JobModalityFilter;
  cv_id?: string;
  sort?: JobSortOrder;
  /**
   * How many postings each source contributes to the page.
   *
   * It is mandatory: the control of the form always sends it, and a
   * request without it would silently use the default of the server.
   */
  per_provider_limit: number;
  /** Number of postings per display page (sliced from backend cache). */
  page_size?: number;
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

/**
 * The match context the frontend sends to the backend.
 *
 * It is the deep match of the ORIGINAL CV against the vacancy: score,
 * gaps and strengths. The backend adds it to the audit prompt and asks
 * the auditor whether the GENERATED CV closed those gaps, so the answer
 * can carry the alignment.
 */
export type MatchContext = {
  score: number;
  gaps: string[];
  strengths: string[];
};

/**
 * The vacancy the generation came from.
 *
 * It travels with the generation flow so the audit panel can show the
 * three numbers (match, ATS and pre-score) with what each one
 * measures, and so the backend receives the gaps of the match.
 */
export type VacancyGenerationContext = {
  job_id: string;
  job_title: string;
  /** The deep AI match of the original CV (null when it was not run). */
  match: JobMatch | null;
  /** The deterministic pre-score of the posting (keyword overlap). */
  prescore: number | null;
};

/**
 * The match context to send to the backend.
 *
 * `null` when the generation did not come from a vacancy: the audit then
 * behaves exactly as it always did (no match context, no alignment).
 */
export function buildMatchContext(
  context: VacancyGenerationContext | null,
): MatchContext | null {
  const match = context?.match;
  if (!match) return null;
  return {
    score: match.score,
    gaps: match.gaps ?? [],
    strengths: match.strengths ?? [],
  };
}

/**
 * One saved search (spec S12).
 *
 * It carries the filters the user chose, the CV it was saved with (if
 * any) and how many postings the last poll found that were not seen
 * before (spec S13).
 */
export type SavedSearch = {
  id: string;
  name: string;
  keywords: string;
  location: string | null;
  freshness_seconds: number | null;
  language: string;
  modality: string;
  cv_id: string | null;
  created_at: string | null;
  /** Moment of the last poll; null when it was never polled. */
  last_polled_at: string | null;
  alerts_enabled: boolean;
  /** Postings the last poll found that were not seen before. */
  new_count: number;
};

/**
 * A posting the alert found, in the reduced shape the alert exposes:
 * enough to show it and to open it, without asking the provider again.
 */
export type NewJobPosting = {
  id: string;
  title: string;
  company: string;
  location: string;
  age_text: string | null;
  url: string;
};

/** Body of `POST /api/jobs/saved-searches`. */
export type SavedSearchCreateRequest = {
  name: string;
  keywords: string;
  location?: string;
  freshness_seconds?: number;
  language?: JobLanguageFilter;
  modality?: JobModalityFilter;
  cv_id?: string;
  alerts_enabled?: boolean;
};

/** Answer of `GET /api/jobs/saved-searches`. */
export type SavedSearchListResponse = {
  saved_searches: SavedSearch[];
};

/** Answer of `POST /api/jobs/saved-searches` (one saved search). */
export type SavedSearchResponse = SavedSearch;

/** Answer of `DELETE /api/jobs/saved-searches/{id}`. */
export type SavedSearchDeleteResponse = {
  saved_search_id: string;
  deleted: boolean;
};

/** Answer of `GET /api/jobs/saved-searches/{id}/new`. */
export type SavedSearchNewResponse = {
  saved_search_id: string;
  new_postings: NewJobPosting[];
  count: number;
};

/** Answer of `POST /api/jobs/saved-searches/{id}/poll`. */
export type SavedSearchPollResponse = SavedSearchNewResponse & {
  /** False when the floor stopped the poll (nothing was asked). */
  polled: boolean;
  /** When the search may be polled again. */
  next_poll_at: string | null;
};
