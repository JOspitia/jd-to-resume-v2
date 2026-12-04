import { useCallback, useRef, useState } from 'react';

import {
  JobsApiError,
  getJob,
  matchJob,
  searchJobs,
  uploadCv,
} from '../lib/jobsApi';
import {
  JOB_FRESHNESS_OPTIONS,
  type JobFreshnessId,
  type JobLanguageFilter,
  type JobMatch,
  type JobModalityFilter,
  type JobPosting,
  type JobSearchMeta,
  type JobSearchRequest,
  type JobSortOrder,
} from '../types/jobs';

/**
 * useJobSearch — the state machine of the "Vacantes" tab.
 *
 * It owns four independent pieces of state:
 *   1. the uploaded CV (`cv_id` handle returned by `POST /api/jobs/cv`),
 *   2. the filters of the search,
 *   3. the result list and its meta (source / cached / stale),
 *   4. the selected posting, its detail and the deep match.
 *
 * Every error is kept, never swallowed: each one carries a `kind` that
 * the UI turns into the right message (a throttled provider offers a
 * retry, an expired CV asks for the CV again).
 */

/** Status of the CV upload. */
export type CvStatus = 'idle' | 'uploading' | 'ready' | 'error';

/** Status of the search itself. */
export type JobSearchStatus = 'idle' | 'searching' | 'success' | 'error';

/** Status of the detail request of the selected posting. */
export type JobDetailStatus = 'idle' | 'loading' | 'ready' | 'error';

/** Status of the deep match. */
export type JobMatchStatus = 'idle' | 'loading' | 'success' | 'error';

/**
 * What went wrong, in the terms the UI needs.
 *
 *   * `throttled`  — the provider refused (503): offer a retry.
 *   * `cv_expired` — the `cv_id` is unknown or expired (404): ask for the CV again.
 *   * `not_found`  — the posting is gone (404).
 *   * `invalid`    — the request was rejected (422).
 *   * `network`    — the request never reached the server.
 *   * `generic`    — anything else.
 */
export type JobsErrorKind =
  | 'throttled'
  | 'cv_expired'
  | 'not_found'
  | 'invalid'
  | 'network'
  | 'generic';

/** An error plus the reason it happened. */
export type JobsError = {
  kind: JobsErrorKind;
  message: string;
};

/**
 * Turns a failed call into a message the user can act on.
 *
 * The server's own detail is appended (never dropped): the user sees
 * both what went wrong and why the backend said so.
 */
function describeError(error: unknown): JobsError {
  if (!(error instanceof JobsApiError)) {
    return {
      kind: 'generic',
      message: 'Ocurrió un error inesperado. Intentá de nuevo.',
    };
  }

  const detail = error.detail.trim();
  const suffix = detail ? ` Detalle del servidor: ${detail}` : '';

  switch (error.status) {
    case 503:
      return {
        kind: 'throttled',
        message:
          'La fuente de vacantes está temporalmente limitada o falló al responder: nos rechaza las consultas porque llegamos demasiado rápido. Esperá un momento e intentá de nuevo.' +
          suffix,
      };
    case 404:
      // The backend writes "CV '...' is unknown or expired" for the CV
      // and "Job posting '...' was not found" for a posting.
      if (/\bCV\b/.test(detail)) {
        return {
          kind: 'cv_expired',
          message:
            'Tu CV ya no está en el servidor (se expiró o el backend se reinició). Subilo de nuevo para poder comparar el match.' +
            suffix,
        };
      }
      return {
        kind: 'not_found',
        message: 'No encontramos esa vacante: ya no está disponible.' + suffix,
      };
    case 422:
      return {
        kind: 'invalid',
        message: 'La búsqueda no es válida. Revisá los filtros e intentá de nuevo.' + suffix,
      };
    case 0:
      return {
        kind: 'network',
        message: 'No pudimos conectarnos con el servidor. Revisá tu conexión e intentá de nuevo.' + suffix,
      };
    default:
      return {
        kind: 'generic',
        message: 'No pudimos completar la operación. Intentá de nuevo.' + suffix,
      };
  }
}

/** Message of a CV upload that the backend could not read. */
function describeCvError(error: unknown): JobsError {
  if (error instanceof JobsApiError && error.status === 422) {
    return {
      kind: 'invalid',
      message:
        'No pudimos extraer texto de ese PDF. Subí un PDF con texto seleccionable (no una imagen escaneada).',
    };
  }
  if (error instanceof JobsApiError && error.status === 503) {
    return {
      kind: 'throttled',
      message:
        'La fuente de vacantes está temporalmente limitada. Esperá un momento e intentá de nuevo.',
    };
  }
  return describeError(error);
}

export function useJobSearch() {
  // === CV upload ===

  const [cvFile, setCvFile] = useState<File | null>(null);
  const [cvId, setCvId] = useState<string | null>(null);
  const [cvStatus, setCvStatus] = useState<CvStatus>('idle');
  const [cvError, setCvError] = useState<JobsError | null>(null);
  const [cvCharacters, setCvCharacters] = useState<number | null>(null);
  const [cvLanguage, setCvLanguage] = useState<string | null>(null);

  // === Filters ===

  const [keywords, setKeywords] = useState('');
  const [location, setLocation] = useState('');
  const [freshness, setFreshness] = useState<JobFreshnessId>('any');
  const [language, setLanguage] = useState<JobLanguageFilter>('any');
  const [modality, setModality] = useState<JobModalityFilter>('any');
  const [sort, setSort] = useState<JobSortOrder>('recent');

  // === Results ===

  const [status, setStatus] = useState<JobSearchStatus>('idle');
  const [error, setError] = useState<JobsError | null>(null);
  const [postings, setPostings] = useState<JobPosting[]>([]);
  const [meta, setMeta] = useState<JobSearchMeta | null>(null);

  // === Selected posting ===

  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [detail, setDetail] = useState<JobPosting | null>(null);
  const [detailStatus, setDetailStatus] = useState<JobDetailStatus>('idle');
  const [detailError, setDetailError] = useState<JobsError | null>(null);

  // === Deep match ===

  const [match, setMatch] = useState<JobMatch | null>(null);
  const [matchStatus, setMatchStatus] = useState<JobMatchStatus>('idle');
  const [matchError, setMatchError] = useState<JobsError | null>(null);

  /**
   * The last operation that failed, so "Reintentar" can repeat exactly
   * that one instead of guessing.
   */
  const lastFailedAction = useRef<'search' | 'detail' | 'match' | null>(null);

  /** Uploads a CV and keeps the `cv_id` the backend returns. */
  const handleCvFile = useCallback(async (file: File) => {
    setCvFile(file);
    setCvStatus('uploading');
    setCvError(null);

    try {
      const uploaded = await uploadCv(file);
      setCvId(uploaded.cv_id);
      setCvCharacters(uploaded.characters);
      setCvLanguage(uploaded.language);
      setCvStatus('ready');
      // A new CV invalidates the previous match.
      setMatch(null);
      setMatchStatus('idle');
      setMatchError(null);
    } catch (err) {
      setCvId(null);
      setCvCharacters(null);
      setCvLanguage(null);
      setCvStatus('error');
      setCvError(describeCvError(err));
    }
  }, []);

  /** Runs the search with the current filters. */
  const handleSearch = useCallback(async () => {
    const trimmedKeywords = keywords.trim();
    if (!trimmedKeywords) {
      setError({
        kind: 'invalid',
        message: 'Escribí un cargo o rol para buscar (por ejemplo "desarrollador de software").',
      });
      setStatus('error');
      return;
    }

    const freshnessOption = JOB_FRESHNESS_OPTIONS.find(
      (option) => option.id === freshness,
    );

    const request: JobSearchRequest = {
      keywords: trimmedKeywords,
      language,
      modality,
      sort: cvId && sort === 'match' ? 'match' : 'recent',
    };

    const trimmedLocation = location.trim();
    if (trimmedLocation) request.location = trimmedLocation;
    if (freshnessOption?.seconds) request.freshness_seconds = freshnessOption.seconds;
    if (cvId) request.cv_id = cvId;

    setStatus('searching');
    setError(null);

    try {
      const response = await searchJobs(request);
      setPostings(response.postings);
      setMeta(response.meta);
      setStatus('success');
      lastFailedAction.current = null;
    } catch (err) {
      const described = describeError(err);
      setError(described);
      setStatus('error');
      lastFailedAction.current = 'search';
      // An expired CV must be uploaded again before the next search.
      if (described.kind === 'cv_expired') {
        setCvId(null);
        setCvStatus('idle');
        setCvCharacters(null);
        setCvLanguage(null);
      }
    }
  }, [cvId, freshness, keywords, language, location, modality, sort]);

  /** Loads the full posting of the selected card. */
  const handleSelectJob = useCallback(async (jobId: string) => {
    setSelectedJobId(jobId);
    setDetail(null);
    setDetailStatus('loading');
    setDetailError(null);
    // The match belongs to the previous posting: it must not be shown
    // next to a different one.
    setMatch(null);
    setMatchStatus('idle');
    setMatchError(null);

    try {
      const posting = await getJob(jobId);
      setDetail(posting);
      setDetailStatus('ready');
      lastFailedAction.current = null;
    } catch (err) {
      const described = describeError(err);
      setDetailError(described);
      setDetailStatus('error');
      lastFailedAction.current = 'detail';
    }
  }, []);

  /** Runs the deep match of the selected posting against the uploaded CV. */
  const handleMatch = useCallback(async () => {
    if (!selectedJobId) return;

    if (!cvId) {
      setMatch(null);
      setMatchStatus('error');
      setMatchError({
        kind: 'cv_expired',
        message: 'Subí tu CV arriba para poder comparar el match con la vacante.',
      });
      return;
    }

    setMatchStatus('loading');
    setMatchError(null);

    try {
      const result = await matchJob(cvId, selectedJobId);
      setMatch(result);
      setMatchStatus('success');
      lastFailedAction.current = null;
    } catch (err) {
      const described = describeError(err);
      setMatchError(described);
      setMatchStatus('error');
      lastFailedAction.current = 'match';
      if (described.kind === 'cv_expired') {
        setCvId(null);
        setCvStatus('idle');
        setCvCharacters(null);
        setCvLanguage(null);
      }
    }
  }, [cvId, selectedJobId]);

  /**
   * Clears the whole tab: the CV handle, the filters and the results.
   *
   * The "Nuevo" button of the tool resets every flow, so the vacancy
   * search is part of it.
   */
  const reset = useCallback(() => {
    setCvFile(null);
    setCvId(null);
    setCvStatus('idle');
    setCvError(null);
    setCvCharacters(null);
    setCvLanguage(null);
    setKeywords('');
    setLocation('');
    setFreshness('any');
    setLanguage('any');
    setModality('any');
    setSort('recent');
    setStatus('idle');
    setError(null);
    setPostings([]);
    setMeta(null);
    setSelectedJobId(null);
    setDetail(null);
    setDetailStatus('idle');
    setDetailError(null);
    setMatch(null);
    setMatchStatus('idle');
    setMatchError(null);
    lastFailedAction.current = null;
  }, []);

  /** Repeats the last failed operation. */
  const handleRetry = useCallback(() => {
    const action = lastFailedAction.current;
    if (action === 'search') {
      void handleSearch();
      return;
    }
    if (action === 'detail' && selectedJobId) {
      void handleSelectJob(selectedJobId);
      return;
    }
    if (action === 'match') {
      void handleMatch();
    }
  }, [handleMatch, handleSearch, handleSelectJob, selectedJobId]);

  return {
    // CV
    cvFile,
    cvId,
    cvStatus,
    cvError,
    cvCharacters,
    cvLanguage,
    handleCvFile,
    // Filters
    keywords,
    setKeywords,
    location,
    setLocation,
    freshness,
    setFreshness,
    language,
    setLanguage,
    modality,
    setModality,
    sort,
    setSort,
    // Results
    status,
    error,
    postings,
    meta,
    handleSearch,
    // Detail
    selectedJobId,
    detail,
    detailStatus,
    detailError,
    handleSelectJob,
    // Match
    match,
    matchStatus,
    matchError,
    handleMatch,
    // Retry
    handleRetry,
    // Reset
    reset,
  };
}

export type JobSearchState = ReturnType<typeof useJobSearch>;
