"""
backend.application.services.job_search_service
===============================================

Use case for job-posting search: asks the configured providers in order,
caches the raw results, and applies the deterministic filters and the
recency ordering on top.

Why the cache sits here and not in the adapter
----------------------------------------------
Providers are throttled hard (LinkedIn answers 429 after a handful of
requests from one IP). The cache therefore stores the *unfiltered*
postings, so changing a filter never costs another request, and an
expired entry is still good enough to answer while a provider is
throttling — reported as ``stale`` so the UI can say so.

Pre-score and ordering
----------------------
The pre-score (:func:`domain.job_prescore.prescore_title`) is computed
*after* the cache lookup, from the CV text the caller passes in. The
cache key stays the query alone, so ranking a list by match never costs
another provider request.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Sequence

from domain.job_freshness import resolve_freshness_bucket
from domain.job_language import detect_posting_language
from domain.job_modality import detect_modality
from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled
from domain.job_prescore import Prescore, prescore_title
from ports.job_search import JobSearchProvider

LANGUAGE_ANY = "any"
MODALITY_ANY = "any"

#: Order by publication date (newest first).
SORT_RECENT = "recent"
#: Order by the deterministic pre-score (highest first).
SORT_MATCH = "match"
_SORTS = (SORT_RECENT, SORT_MATCH)

_CacheKey = tuple[str, str | None, int | None, int]


@dataclass(frozen=True)
class JobSearchResult:
    """Postings plus how they were obtained.

    ``stale`` means the answer comes from an expired cache entry because
    every provider refused; the postings may be out of date.

    ``prescores`` holds one pre-score per posting, aligned by index, and
    is empty when no CV text was supplied (nothing to score against).
    """

    postings: list[JobPosting]
    source: str
    cached: bool
    stale: bool
    prescores: tuple[Prescore | None, ...] = ()


class JobSearchService:
    """Searches postings through a chain of providers."""

    def __init__(
        self,
        providers: Sequence[JobSearchProvider],
        *,
        cache_ttl_seconds: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._providers = list(providers)
        self._cache_ttl_seconds = cache_ttl_seconds
        self._clock = clock
        self._now = now
        # key -> (stored_at, provider_name, raw postings)
        self._cache: dict[_CacheKey, tuple[float, str, list[JobPosting]]] = {}
        # job_id -> (stored_at, posting)
        self._detail_cache: dict[str, tuple[float, JobPosting]] = {}

    # -- public API ---------------------------------------------------------

    def search(
        self,
        keywords: str,
        *,
        location: str | None = None,
        freshness_seconds: int | None = None,
        start: int = 0,
        language: str = LANGUAGE_ANY,
        modality: str = MODALITY_ANY,
        cv_text: str | None = None,
        sort: str = SORT_RECENT,
    ) -> JobSearchResult:
        """Search postings and order them.

        ``cv_text`` is the CV the results are scored against; without it
        there is no pre-score and the list stays ordered by date.
        ``sort='match'`` orders by pre-score (highest first, ties broken
        by recency) and therefore requires a CV text.

        The freshness window is rounded up to the bucket the boards
        expose (see :mod:`domain.job_freshness`), so "the last hour"
        means "today" and not "the last sixty minutes".
        """
        if sort not in _SORTS:
            raise ValueError(f"sort must be one of {list(_SORTS)}, got {sort!r}.")
        if sort == SORT_MATCH and not cv_text:
            raise ValueError(
                "sort='match' requires cv_text: there is no CV to score the postings against."
            )

        freshness_seconds = resolve_freshness_bucket(freshness_seconds)

        query = JobQuery(
            keywords=keywords,
            location=location,
            freshness_seconds=freshness_seconds,
            start=start,
        )
        key: _CacheKey = (query.keywords, query.location, query.freshness_seconds, query.start)
        entry = self._cache.get(key)
        timestamp = self._clock()

        if entry is not None and (timestamp - entry[0]) < self._cache_ttl_seconds:
            return self._result(
                entry,
                language,
                modality,
                freshness_seconds,
                cv_text,
                sort,
                cached=True,
                stale=False,
            )

        last_error: JobSearchError | None = None
        for provider in self._providers:
            try:
                postings = provider.search(query)
            except (JobSearchThrottled, JobSearchError) as exc:
                last_error = exc
                continue
            stored = (timestamp, provider.provider_name, list(postings))
            self._cache[key] = stored
            return self._result(
                stored,
                language,
                modality,
                freshness_seconds,
                cv_text,
                sort,
                cached=False,
                stale=False,
            )

        if entry is not None:
            return self._result(
                entry,
                language,
                modality,
                freshness_seconds,
                cv_text,
                sort,
                cached=True,
                stale=True,
            )
        if last_error is not None:
            raise last_error
        raise JobSearchError("No job search provider is configured.")

    def get_detail(self, job_id: str) -> JobPosting | None:
        """Return the full posting from the first provider that has it.

        The detail is cached: the deep match fetches it for the posting
        the user picked, and the provider throttles hard, so asking for
        the match twice must not cost two requests. An expired entry is
        still served when every provider refuses.
        """
        entry = self._detail_cache.get(job_id)
        timestamp = self._clock()
        if entry is not None and (timestamp - entry[0]) < self._cache_ttl_seconds:
            return entry[1]

        last_error: JobSearchError | None = None
        for provider in self._providers:
            try:
                detail = provider.get_detail(job_id)
            except (JobSearchThrottled, JobSearchError) as exc:
                last_error = exc
                continue
            if detail is not None:
                self._detail_cache[job_id] = (timestamp, detail)
                return detail

        if entry is not None:
            return entry[1]
        if last_error is not None:
            raise last_error
        return None

    # -- internals ----------------------------------------------------------

    def _result(
        self,
        entry: tuple[float, str, list[JobPosting]],
        language: str,
        modality: str,
        freshness_seconds: int | None,
        cv_text: str | None,
        sort: str,
        *,
        cached: bool,
        stale: bool,
    ) -> JobSearchResult:
        _, source, postings = entry
        kept = self._apply_filters(
            postings,
            language=language,
            modality=modality,
            freshness_seconds=freshness_seconds,
        )
        if not cv_text:
            return JobSearchResult(
                postings=kept,
                source=source,
                cached=cached,
                stale=stale,
                prescores=(),
            )

        # The pre-score is computed here, after the cache lookup, so a
        # ranked list costs no extra provider request. The criteria the
        # board published feed the criteria component of the composite.
        prescores = tuple(
            prescore_title(posting.title, cv_text, criteria=posting.criteria)
            for posting in kept
        )
        if sort == SORT_MATCH:
            order = sorted(
                range(len(kept)),
                key=lambda index: (-prescores[index].score, _recency_key(kept[index])),
            )
            kept = [kept[index] for index in order]
            prescores = tuple(prescores[index] for index in order)

        return JobSearchResult(
            postings=kept,
            source=source,
            cached=cached,
            stale=stale,
            prescores=prescores,
        )

    def _apply_filters(
        self,
        postings: list[JobPosting],
        *,
        language: str,
        modality: str,
        freshness_seconds: int | None,
    ) -> list[JobPosting]:
        # The window is already a board bucket (see ``search``), so the
        # cutoff is the granularity the board itself publishes: a
        # posting of today survives the "last week" filter, and a
        # posting of last month does not.
        cutoff = (
            self._now() - timedelta(seconds=freshness_seconds)
            if freshness_seconds is not None
            else None
        )

        kept: list[JobPosting] = []
        for posting in postings:
            # An unknown date is not an old date: the provider already
            # applied its own freshness filter, so hiding it would drop
            # results the user asked for.
            if cutoff is not None and posting.posted_at is not None and posting.posted_at < cutoff:
                continue
            if language != LANGUAGE_ANY:
                if detect_posting_language(posting.title, posting.description) != language:
                    continue
            if modality != MODALITY_ANY:
                detected = detect_modality(
                    title=posting.title,
                    location=posting.location,
                    description=posting.description,
                    criteria=posting.criteria,
                )
                if detected != modality:
                    continue
            kept.append(posting)

        return sorted(kept, key=_recency_key)


def _recency_key(posting: JobPosting) -> tuple[bool, float]:
    """Newest first; postings without a date go last, order preserved."""
    if posting.posted_at is None:
        return (True, 0.0)
    return (False, -posting.posted_at.timestamp())


__all__ = ["SORT_MATCH", "SORT_RECENT", "JobSearchResult", "JobSearchService"]
