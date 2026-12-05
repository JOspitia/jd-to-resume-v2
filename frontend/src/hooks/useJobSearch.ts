import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';

import {
  JobsApiError,
  createSavedSearch,
  deleteSavedSearch,
  getJob,
  listSavedSearches,
  matchJob,
  pollSavedSearch,
  searchJobs,
  uploadCv,
} from '../lib/jobsApi';
import {
  JOB_DEFAULT_PER_PROVIDER_LIMIT,
  JOB_FRESHNESS_OPTIONS,
  type JobFreshnessId,
  type JobLanguageFilter,
  type JobMatch,
  type JobModalityFilter,
  type JobPosting,
  type JobSearchMeta,
  type JobSearchRequest,
  type JobSortOrder,
  type NewJobPosting,
  type SavedSearch,
  type SavedSearchCreateRequest,
} from '../types/jobs';

/**
 * useJobSearch — the state machine of the "Vacantes" tab.
 *
 * It owns five independent pieces of state:
 *   1. the uploaded CV (`cv_id` handle returned by `POST /api/jobs/cv`),
 *   2. the filters of the search,
 *   3. the result list and its meta (source / cached / stale),
 *   4. the selected posting, its detail and the deep match,
 *   5. the saved searches and the new-posting alerts (specs S12, S13).
 *
 * Every error is kept, never swallowed: each one carries a `kind` that
 * the UI turns into the right message (a throttled provider offers a
 * retry, an expired CV asks for the CV again, a poll that arrived too
 * soon says when it can run again).
 */

/** Status of the CV upload. */
export type CvStatus = 'idle' | 'uploading' | 'ready' | 'error';

/** Status of the search itself. */
export type JobSearchStatus = 'idle' | 'searching' | 'success' | 'error';

/** Status of the detail request of the selected posting. */
export type JobDetailStatus = 'idle' | 'loading' | 'ready' | 'error';

/** Status of the deep match. */
export type JobMatchStatus = 'idle' | 'loading' | 'success' | 'error';

/** Status of the list of saved searches. */
export type SavedSearchStatus = 'idle' | 'loading' | 'ready' | 'error';

/**
 * What went wrong, in the terms the UI needs.
 *
 *   * `throttled`  — the provider refused (503): offer a retry.
 *   * `cv_expired` — the `cv_id` is unknown or expired (404): ask for the CV again.
 *   * `not_found`  — the posting is gone (404).
 *   * `invalid`    — the request was rejected (422).
 *   * `too_soon`   — the poll arrived before the floor (429): say when it can run.
 *   * `network`    — the request never reached the server.
 *   * `generic`    — anything else.
 */
export type JobsErrorKind =
  | 'throttled'
  | 'cv_expired'
  | 'not_found'
  | 'invalid'
  | 'too_soon'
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
    case 429:
      // The backend refuses a poll that arrives before the floor: the
      // provider limits per IP and the polling is what drains that
      // budget fastest. The detail says when it can run again.
      return {
        kind: 'too_soon',
        message:
          'Esta búsqueda guardada se consultó hace poco y todavía no se puede consultar de nuevo: la fuente de vacantes limita las consultas por IP y no queremos agotarla. El detalle del servidor dice cuándo se puede volver a consultar.' +
          suffix,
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

/**
 * The freshness window of a saved search, as the form offers it.
 *
 * The backend stores the window in seconds; the form offers named
 * options. A window the form does not know (saved from another client)
 * falls back to the smallest bucket that covers it, the same way the
 * backend rounds a window up: no filter would silently widen the search,
 * and a wrong window would narrow it.
 */
function freshnessIdFor(seconds: number | null): JobFreshnessId {
  if (!seconds) return 'any';
  const exact = JOB_FRESHNESS_OPTIONS.find((item) => item.seconds === seconds);
  if (exact) return exact.id;
  const covering = JOB_FRESHNESS_OPTIONS.filter(
    (item) => item.seconds !== null && item.seconds >= seconds,
  ).sort((a, b) => (a.seconds ?? 0) - (b.seconds ?? 0));
  return covering.length > 0 ? covering[0].id : 'any';
}

/**
 * How many postings each source contributes to the page.
 *
 * The control lives in the form and the request lives in the hook, and
 * the two are siblings in the tree: the tab renders the form and calls
 * the hook, so a prop would have to travel through the tab. The value
 * therefore lives in this tiny store — the form writes it, the hook
 * reads it when it builds the request.
 */
let perProviderLimit: number = JOB_DEFAULT_PER_PROVIDER_LIMIT;
const perProviderLimitListeners = new Set<() => void>();

/** Notifies the subscribers when the limit changes. */
export function subscribePerProviderLimit(listener: () => void): () => void {
  perProviderLimitListeners.add(listener);
  return () => {
    perProviderLimitListeners.delete(listener);
  };
}

/** The limit the user chose. */
export function getPerProviderLimit(): number {
  return perProviderLimit;
}

/** Records the limit the user chose. */
export function setPerProviderLimit(value: number): void {
  if (value === perProviderLimit) return;
  perProviderLimit = value;
  perProviderLimitListeners.forEach((listener) => listener());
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
  /**
   * The default window is the last week: the user asked for the most
   * recent postings (minutes, hours, days), and "any date" let a posting
   * from seven months ago into the list. The wider windows stay available
   * as an explicit choice.
   */
  const [freshness, setFreshness] = useState<JobFreshnessId>('week');
  const [language, setLanguage] = useState<JobLanguageFilter>('any');
  const [modality, setModality] = useState<JobModalityFilter>('any');
  /**
   * The default order is the match, highest first: the user asked for the
   * list ordered from 100% down. The request falls back to "recent" while
   * there is no CV, because the backend rejects `sort=match` without one.
   */
  const [sort, setSort] = useState<JobSortOrder>('match');
  /**
   * How many postings each source contributes to the page.
   *
   * It lives in a tiny shared store (see above): the control is in the
   * form and the request is built here.
   */
  const perProviderLimit = useSyncExternalStore(
    subscribePerProviderLimit,
    getPerProviderLimit,
    getPerProviderLimit,
  );

  // === Results ===

  const [status, setStatus] = useState<JobSearchStatus>('idle');
  const [error, setError] = useState<JobsError | null>(null);
  const [postings, setPostings] = useState<JobPosting[]>([]);
  const [meta, setMeta] = useState<JobSearchMeta | null>(null);
  /** How many postings this query already asked for: the next page offset. */
  const [nextStart, setNextStart] = useState(0);
  /** False once a page came back empty: there is nothing more to load. */
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState<JobsError | null>(null);

  // === Selected posting ===

  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [detail, setDetail] = useState<JobPosting | null>(null);
  const [detailStatus, setDetailStatus] = useState<JobDetailStatus>('idle');
  const [detailError, setDetailError] = useState<JobsError | null>(null);

  // === Deep match ===

  const [match, setMatch] = useState<JobMatch | null>(null);
  const [matchStatus, setMatchStatus] = useState<JobMatchStatus>('idle');
  const [matchError, setMatchError] = useState<JobsError | null>(null);

  // === Saved searches and alerts (specs S12, S13) ===

  const [savedSearches, setSavedSearches] = useState<SavedSearch[]>([]);
  const [savedSearchStatus, setSavedSearchStatus] = useState<SavedSearchStatus>('idle');
  const [savedSearchError, setSavedSearchError] = useState<JobsError | null>(null);
  /** The name the user typed for the search to save. */
  const [savedSearchName, setSavedSearchName] = useState('');
  const [savingSavedSearch, setSavingSavedSearch] = useState(false);
  /** The saved search being polled right now (null when none is). */
  const [pollingSavedSearchId, setPollingSavedSearchId] = useState<string | null>(null);
  /** The postings the last poll found, and the search they belong to. */
  const [newPostings, setNewPostings] = useState<NewJobPosting[]>([]);
  const [newPostingsSearchId, setNewPostingsSearchId] = useState<string | null>(null);
  /** The saved search that was just loaded into the form. */
  const [openedSavedSearchName, setOpenedSavedSearchName] = useState<string | null>(null);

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
    if (!trimmedKeywords && !cvId) {
      setError({
        kind: 'invalid',
        message: 'Escribí un cargo o rol para buscar, o subí tu CV para buscar automáticamente.',
      });
      setStatus('error');
      return;
    }

    const freshnessOption = JOB_FRESHNESS_OPTIONS.find(
      (option) => option.id === freshness,
    );

    const request: JobSearchRequest = {
      language,
      modality,
      sort: cvId && sort === 'match' ? 'match' : 'recent',
      per_provider_limit: perProviderLimit,
      page_size: 20,
    };

    if (trimmedKeywords) request.keywords = trimmedKeywords;
    const trimmedLocation = location.trim();
    if (trimmedLocation) request.location = trimmedLocation;
    if (freshnessOption?.seconds) request.freshness_seconds = freshnessOption.seconds;
    if (cvId) request.cv_id = cvId;

    setStatus('searching');
    setError(null);
    setLoadMoreError(null);

    try {
      const response = await searchJobs(request);
      setPostings(response.postings);
      setMeta(response.meta);
      setNextStart(response.postings.length);
      setHasMore(response.postings.length > 0);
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
  }, [cvId, freshness, keywords, language, location, modality, perProviderLimit, sort]);

  /**
   * "Cargar más": asks the backend for the next page of the same query.
   *
   * The backend answers with the whole accumulated list of the query (it
   * merges the pages of every source and removes the duplicates), so the
   * list is replaced and never appended twice.
   *
   * Every page is a provider request, so only one may be in flight, and a
   * page that comes back empty ends the pagination. A provider that
   * refuses is reported as such: it must not read as "there are no more
   * results".
   */
  const handleLoadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return;
    const trimmedKeywords = keywords.trim();
    if (!trimmedKeywords && !cvId) return;

    // How many postings the list holds now: the backend answers with the
    // whole accumulated list, so a list that did not grow is a list that
    // has no more pages.
    const previousCount = postings.length;

    const freshnessOption = JOB_FRESHNESS_OPTIONS.find(
      (option) => option.id === freshness,
    );

    const request: JobSearchRequest = {
      language,
      modality,
      sort: cvId && sort === 'match' ? 'match' : 'recent',
      start: nextStart,
      per_provider_limit: perProviderLimit,
      page_size: 20,
    };

    if (trimmedKeywords) request.keywords = trimmedKeywords;
    const trimmedLocation = location.trim();
    if (trimmedLocation) request.location = trimmedLocation;
    if (freshnessOption?.seconds) request.freshness_seconds = freshnessOption.seconds;
    if (cvId) request.cv_id = cvId;

    setLoadingMore(true);
    setLoadMoreError(null);

    try {
      const response = await searchJobs(request);
      // The backend answers with the WHOLE accumulated list of the query:
      // it merges the pages of every source and removes the duplicates
      // itself. The list is therefore replaced, never appended twice.
      setPostings(response.postings);
      setMeta(response.meta);
      setNextStart(response.postings.length);
      // A page that brings nothing new ends the pagination.
      setHasMore(response.postings.length > previousCount);
      lastFailedAction.current = null;
    } catch (err) {
      setLoadMoreError(describeError(err));
      lastFailedAction.current = null;
    } finally {
      setLoadingMore(false);
    }
  }, [
    cvId,
    freshness,
    hasMore,
    keywords,
    language,
    loadingMore,
    location,
    modality,
    nextStart,
    perProviderLimit,
    postings.length,
    sort,
  ]);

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
   * Loads the saved searches and how many new postings each one has.
   *
   * It never polls: the backend answers with what the last poll found.
   */
  const handleLoadSavedSearches = useCallback(async () => {
    setSavedSearchStatus('loading');
    try {
      const response = await listSavedSearches();
      setSavedSearches(response.saved_searches);
      setSavedSearchStatus('ready');
    } catch (err) {
      setSavedSearchError(describeError(err));
      setSavedSearchStatus('error');
    }
  }, []);

  /**
   * The saved searches are fetched once, not on every visit to the tab.
   *
   * They live in the backend and survive a restart, so re-fetching them
   * when the user comes back to the tab only spent the request budget.
   * After a change (save, delete, poll) the list is refreshed on purpose
   * (see those handlers), and the user can always ask for a refresh.
   *
   * The guard is a ref, not a state: React's StrictMode runs every effect
   * twice in development, and the state would be reset between the two
   * runs while the ref survives it.
   */
  const savedSearchesLoaded = useRef(false);
  useEffect(() => {
    if (savedSearchesLoaded.current) return;
    savedSearchesLoaded.current = true;
    void handleLoadSavedSearches();
  }, [handleLoadSavedSearches]);

  /** Saves the current search under the name the user typed. */
  const handleSaveSearch = useCallback(async () => {
    const name = savedSearchName.trim();
    const trimmedKeywords = keywords.trim();
    if (!name) {
      setSavedSearchError({
        kind: 'invalid',
        message:
          'Escribí un nombre para la búsqueda guardada (por ejemplo "Backend Python").',
      });
      return;
    }
    if (!trimmedKeywords) {
      setSavedSearchError({
        kind: 'invalid',
        message:
          'No hay ningún cargo en el formulario: escribí uno antes de guardar la búsqueda.',
      });
      return;
    }

    const request: SavedSearchCreateRequest = {
      name,
      keywords: trimmedKeywords,
      language,
      modality,
    };
    const trimmedLocation = location.trim();
    if (trimmedLocation) request.location = trimmedLocation;
    const freshnessOption = JOB_FRESHNESS_OPTIONS.find(
      (option) => option.id === freshness,
    );
    if (freshnessOption?.seconds) request.freshness_seconds = freshnessOption.seconds;
    if (cvId) request.cv_id = cvId;

    setSavingSavedSearch(true);
    setSavedSearchError(null);
    try {
      await createSavedSearch(request);
      setSavedSearchName('');
      setOpenedSavedSearchName(null);
      await handleLoadSavedSearches();
    } catch (err) {
      setSavedSearchError(describeError(err));
    } finally {
      setSavingSavedSearch(false);
    }
  }, [
    cvId,
    freshness,
    handleLoadSavedSearches,
    keywords,
    language,
    location,
    modality,
    savedSearchName,
  ]);

  /** Forgets a saved search (the backend also forgets its postings). */
  const handleDeleteSavedSearch = useCallback(
    async (savedSearchId: string) => {
      setSavedSearchError(null);
      try {
        await deleteSavedSearch(savedSearchId);
        if (newPostingsSearchId === savedSearchId) {
          setNewPostings([]);
          setNewPostingsSearchId(null);
        }
        await handleLoadSavedSearches();
      } catch (err) {
        setSavedSearchError(describeError(err));
      }
    },
    [handleLoadSavedSearches, newPostingsSearchId],
  );

  /**
   * Polls one saved search now.
   *
   * The backend refuses it when the floor has not elapsed (429): the
   * error then says when the search can run again.
   */
  const handlePollSavedSearch = useCallback(
    async (savedSearchId: string) => {
      setPollingSavedSearchId(savedSearchId);
      setSavedSearchError(null);
      try {
        const response = await pollSavedSearch(savedSearchId);
        setNewPostings(response.new_postings);
        setNewPostingsSearchId(savedSearchId);
        await handleLoadSavedSearches();
      } catch (err) {
        setSavedSearchError(describeError(err));
      } finally {
        setPollingSavedSearchId(null);
      }
    },
    [handleLoadSavedSearches],
  );

  /** Loads the filters of a saved search into the form again. */
  const handleOpenSavedSearch = useCallback(
    (savedSearchId: string) => {
      const saved = savedSearches.find((item) => item.id === savedSearchId);
      if (!saved) return;

      setKeywords(saved.keywords);
      setLocation(saved.location ?? '');
      setFreshness(freshnessIdFor(saved.freshness_seconds));
      setLanguage(
        saved.language === 'es' || saved.language === 'en' ? saved.language : 'any',
      );
      setModality(
        saved.modality === 'remote' ||
          saved.modality === 'onsite' ||
          saved.modality === 'hybrid'
          ? saved.modality
          : 'any',
      );
      // The CV the search was saved with, when the session has none:
      // the user gets the same comparison he had when he saved it.
      if (saved.cv_id && !cvId) setCvId(saved.cv_id);
      setOpenedSavedSearchName(saved.name);
    },
    [cvId, savedSearches],
  );

  /**
   * Clears the whole tab: the CV handle, the filters and the results.
   *
   * The "Nuevo" button of the tool resets every flow, so the vacancy
   * search is part of it. The saved searches themselves stay: they live
   * in the backend and the user asked for them to survive.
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
    setFreshness('week');
    setLanguage('any');
    setModality('any');
    setSort('match');
    setPerProviderLimit(JOB_DEFAULT_PER_PROVIDER_LIMIT);
    setStatus('idle');
    setError(null);
    setPostings([]);
    setMeta(null);
    setNextStart(0);
    setHasMore(false);
    setLoadingMore(false);
    setLoadMoreError(null);
    setSelectedJobId(null);
    setDetail(null);
    setDetailStatus('idle');
    setDetailError(null);
    setMatch(null);
    setMatchStatus('idle');
    setMatchError(null);
    // The saved searches stay in the list (they are persisted in the
    // backend); what the tab owned of them is cleared.
    setSavedSearchName('');
    setSavedSearchError(null);
    setNewPostings([]);
    setNewPostingsSearchId(null);
    setOpenedSavedSearchName(null);
    setPollingSavedSearchId(null);
    setSavingSavedSearch(false);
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
    perProviderLimit,
    // Results
    status,
    error,
    postings,
    meta,
    handleSearch,
    hasMore,
    loadingMore,
    loadMoreError,
    handleLoadMore,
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
    // Saved searches and alerts
    savedSearches,
    savedSearchStatus,
    savedSearchError,
    savedSearchName,
    setSavedSearchName,
    savingSavedSearch,
    pollingSavedSearchId,
    newPostings,
    newPostingsSearchId,
    openedSavedSearchName,
    handleLoadSavedSearches,
    handleSaveSearch,
    handleDeleteSavedSearch,
    handlePollSavedSearch,
    handleOpenSavedSearch,
    // Retry
    handleRetry,
    // Reset
    reset,
  };
}

export type JobSearchState = ReturnType<typeof useJobSearch>;
