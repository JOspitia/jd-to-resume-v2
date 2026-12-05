"""
backend.application.services.job_search_service
===============================================

Use case for job-posting search: asks **every** configured provider,
merges what they answered into one list, and applies the deterministic
filters and the recency ordering on top.

Every source answers
--------------------
The chain used to stop at the first provider that answered. The user
therefore only ever saw the offers of LinkedIn — the first provider of
the default chain — and none of the boards that were implemented next
to it. Now every provider of the chain is asked: a provider that fails
(throttled, broken) is *skipped*, its failure is reported, and it does
not lose the search. When every provider fails, the answer falls back
to the cache entry of the query (as before) and, when there is none, the
last error is raised.

The merge is round-robin
------------------------
The merged list takes one posting of each source in turn, so the list
shows the variety of the sources instead of thirty cards of the first
one. The same posting can arrive twice (BuscoTrabajo publishes the
postings of the other boards): it is recognized by its URL — without
the query string and without the trailing slash — or, when it has no
URL, by its title and its company. The first occurrence wins, so the
order of the chain decides which source represents it.

What a search costs
-------------------
Two caches keep a search from spending what it already paid for:

* the **page cache** of the service, one entry per provider and offset:
  a page that was already fetched is not fetched again, so a repeated
  search costs no request at all;
* the **accumulated list** of the query, which keeps the pages the user
  already has: "Cargar más" asks with ``start > 0`` and every provider
  continues where it stopped instead of starting over. ``start == 0`` is
  a fresh search: the accumulation starts over and every provider is
  asked for its first page.

Every provider also declares two things of its own:

* ``cache_ttl_seconds`` — how long its page stays cached. ``None``
  means "the global TTL of the service".
* ``max_searches_per_hour`` — how many searches it may be asked per
  hour. A provider over its budget is *skipped* (and the reason is
  reported) instead of being asked: nothing is spent. Only the real
  requests count against the budget; a provider served from the cache
  spends nothing.

Pre-score and ordering
-----------------------
The pre-score (:func:`domain.job_prescore.prescore_title`) is computed
*after* the cache lookup, from the CV text the caller passes in. The
cache key stays the query alone, so ranking a list by match never costs
another provider request. The pre-score reads the description only when
the provider already carried it in the listing: the detail of a posting
is the scarce resource of a provider and it is never fetched for the
whole list.

How many postings per source
-----------------------------
The page of a provider is capped by the per-provider limit: the
constructor wins over the environment, and the environment wins over the
default. A search may ask for another limit (``per_provider_limit``),
which wins over both: the user chooses how many postings per source the
list shows. The cap is applied when the page is *used*, not when it is
cached, so a bigger limit is served from the page that was already paid
for instead of costing another request.
"""

from __future__ import annotations

import os
import time
import urllib.parse
from dataclasses import dataclass, replace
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

#: How many postings one provider contributes to a page of the result.
#:
#: Ten was too short: a common role yields dozens of postings and the
#: good matches were cut off at the end of the list.
DEFAULT_PER_PROVIDER_LIMIT = 25

#: The environment variable that sets the per-provider limit.
PER_PROVIDER_LIMIT_ENV = "JOB_SEARCH_PER_PROVIDER_LIMIT"

#: The window of the hourly budget of a provider, in seconds.
BUDGET_WINDOW_SECONDS = 3600.0

#: The key of a query: the same query always accumulates the same list.
_QueryKey = tuple[str, str | None, int | None]

#: The key of a cached page: provider, query and offset.
_PageKey = tuple[str, str, str | None, int | None, int]


@dataclass(frozen=True)
class JobSearchResult:
    """Postings plus how they were obtained.

    ``stale`` means the answer comes from an expired cache entry because
    every provider refused; the postings may be out of date.

    ``prescores`` holds one pre-score per posting, aligned by index, and
    is empty when no CV text was supplied (nothing to score against).

    ``sources`` names every source that answered and how many postings
    each of them contributed to the list, and ``failures`` names the
    sources that did not answer and why. Both are additive: ``source``
    still names the first source that answered.
    """

    postings: list[JobPosting]
    source: str
    cached: bool
    stale: bool
    prescores: tuple[Prescore | None, ...] = ()
    sources: tuple[tuple[str, int], ...] = ()
    failures: tuple[tuple[str, str], ...] = ()


@dataclass
class _MergedEntry:
    """What a query accumulated between two calls."""

    timestamp: float
    #: (source, posting) of every posting of the list, in merge order.
    pairs: list[tuple[str, JobPosting]]
    #: The offset every provider reached: where it continues from.
    next_offsets: dict[str, int]
    #: The sources that answered, with how many postings each has.
    sources: tuple[tuple[str, int], ...]
    #: The first source that answered.
    source: str


def _resolve_per_provider_limit(value: int | None) -> int:
    """Return how many postings one provider contributes to a page.

    The constructor wins over the environment, and the environment wins
    over the default. A value that is not a positive number is ignored:
    a typo must not empty the list.
    """
    if value is not None:
        return value if value > 0 else DEFAULT_PER_PROVIDER_LIMIT
    raw = os.getenv(PER_PROVIDER_LIMIT_ENV)
    if raw:
        try:
            parsed = int(raw.strip())
        except ValueError:
            return DEFAULT_PER_PROVIDER_LIMIT
        if parsed > 0:
            return parsed
    return DEFAULT_PER_PROVIDER_LIMIT


def _normalized_url(url: str) -> str:
    """Return the URL that identifies a posting.

    The query string and the trailing slash are dropped: the same offer
    is published with a different link by every board that carries it.
    """
    if not url:
        return ""
    parts = urllib.parse.urlsplit(url.strip())
    path = parts.path.rstrip("/")
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))


def _normalized_text(text: str) -> str:
    """Return a text that identifies a posting: lowercased, one space."""
    return " ".join(text.lower().split())


def _dedup_key(posting: JobPosting) -> tuple[str, ...]:
    """Return the key that recognizes the same posting of two sources.

    The URL is the key, and the title with the company is the fallback
    for the postings that publish no link.
    """
    url = _normalized_url(posting.url)
    if url:
        return ("url", url)
    title = _normalized_text(posting.title)
    company = _normalized_text(posting.company)
    if title or company:
        return ("title-company", title, company)
    return ("id", posting.source, posting.id)


def _round_robin(pages: list[tuple[str, list[JobPosting]]]) -> list[tuple[str, JobPosting]]:
    """Interleave the pages of the sources, one posting of each in turn."""
    merged: list[tuple[str, JobPosting]] = []
    index = 0
    while True:
        added = False
        for name, postings in pages:
            if index < len(postings):
                merged.append((name, postings[index]))
                added = True
        if not added:
            return merged
        index += 1


class JobSearchService:
    """Searches postings through a chain of providers.

    Every provider of the chain is asked on every search; the chain does
    not stop at the first one that answers. The pages are cached per
    provider, the pages the user already has are accumulated, and every
    provider may declare an hourly budget that keeps a paid quota from
    being burned by accident.
    """

    def __init__(
        self,
        providers: Sequence[JobSearchProvider],
        *,
        cache_ttl_seconds: float = 300.0,
        per_provider_limit: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._providers = list(providers)
        self._cache_ttl_seconds = cache_ttl_seconds
        self._per_provider_limit = _resolve_per_provider_limit(per_provider_limit)
        self._clock = clock
        self._now = now
        # (provider, keywords, location, freshness, offset) -> (stored_at, postings)
        self._page_cache: dict[_PageKey, tuple[float, list[JobPosting]]] = {}
        # query -> what the query accumulated
        self._merged: dict[_QueryKey, _MergedEntry] = {}
        # job_id -> (stored_at, posting)
        self._detail_cache: dict[str, tuple[float, JobPosting]] = {}
        # provider -> the moments of the real requests of the last hour
        self._budget: dict[str, list[float]] = {}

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
        per_provider_limit: int | None = None,
    ) -> JobSearchResult:
        """Search postings and order them.

        Every provider of the chain is asked. A provider that fails is
        skipped and its failure is reported in ``failures``; the search
        is not lost. When every provider fails, the accumulated list of
        the query is served (as ``stale`` when it expired) and, when
        there is none, the last error is raised.

        ``cv_text`` is the CV the results are scored against; without it
        there is no pre-score and the list stays ordered by date.
        ``sort='match'`` orders by pre-score (highest first, ties broken
        by recency) and therefore requires a CV text.

        ``start`` is the pagination of the *user*, not of a provider:
        ``0`` is a fresh search (the accumulation starts over) and a
        positive value asks every provider for the page that follows
        the one it delivered.

        ``per_provider_limit`` is how many postings one provider
        contributes to this page. It wins over the limit of the service
        (and over the environment); a value that is not a positive
        number is ignored.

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
        timestamp = self._clock()
        query_key: _QueryKey = (query.keywords, query.location, query.freshness_seconds)

        entry = self._merged.get(query_key)
        entry_is_fresh = (
            entry is not None and (timestamp - entry.timestamp) < self._cache_ttl_seconds
        )

        if start == 0:
            # A fresh search: the accumulation starts over and every
            # provider is asked for its first page.
            pairs: list[tuple[str, JobPosting]] = []
            next_offsets: dict[str, int] = {}
            fallback_offset = 0
        elif entry_is_fresh and entry is not None:
            # "Cargar más": every provider continues where it stopped.
            pairs = list(entry.pairs)
            next_offsets = dict(entry.next_offsets)
            fallback_offset = 0
        else:
            # There is nothing to continue from: the providers are asked
            # for the page the caller asked for.
            pairs = []
            next_offsets = {}
            fallback_offset = start

        pages: list[tuple[str, list[JobPosting]]] = []
        failures: list[tuple[str, str]] = []
        last_error: JobSearchError | None = None
        fetched = False
        limit = self._limit_for(per_provider_limit)

        for provider in self._providers:
            name = provider.provider_name
            offset = next_offsets.get(name, fallback_offset)

            page_key: _PageKey = (
                name,
                query.keywords,
                query.location,
                query.freshness_seconds,
                offset,
            )
            cached = self._page_cache.get(page_key)
            ttl = self._provider_ttl(provider)
            if cached is not None and (timestamp - cached[0]) < ttl:
                # The page was already paid for: it costs nothing. The
                # limit is applied now, not when it was cached: asking
                # for more postings is served from the same page.
                postings = list(cached[1])[:limit]
            else:
                budget = getattr(provider, "max_searches_per_hour", None)
                if budget is not None and self._budget_used(name, timestamp) >= budget:
                    # The provider is over its budget: it is not asked,
                    # so nothing is spent.
                    failures.append((name, f"hourly budget exhausted ({budget} per hour)"))
                    continue
                self._budget_spend(name, timestamp)
                try:
                    raw = list(provider.search(replace(query, start=offset)))
                except (JobSearchThrottled, JobSearchError) as exc:
                    last_error = exc
                    failures.append((name, str(exc)))
                    continue
                postings = raw[:limit]
                # The whole page is cached: the limit is a cap of what
                # the list shows, not a cap of what was paid for.
                self._page_cache[page_key] = (timestamp, raw)
                fetched = True

            pages.append((name, postings))
            # The offset of the provider advances by what it delivered:
            # a provider that delivers nothing stays where it was.
            next_offsets[name] = offset + len(postings)

        if not pages:
            # Nobody answered.
            if entry is not None:
                return self._result(
                    entry.pairs,
                    entry.sources,
                    entry.source,
                    failures,
                    language,
                    modality,
                    freshness_seconds,
                    cv_text,
                    sort,
                    cached=True,
                    stale=not entry_is_fresh,
                )
            if last_error is not None:
                raise last_error
            if failures:
                raise JobSearchError(
                    "No job search provider answered the search: "
                    + "; ".join(f"{name}: {reason}" for name, reason in failures)
                )
            raise JobSearchError("No job search provider is configured.")

        # The merge: the sources in turn, and the same posting of two
        # sources only once (the first occurrence wins).
        seen = {_dedup_key(posting) for _, posting in pairs}
        for name, posting in _round_robin(pages):
            key = _dedup_key(posting)
            if key in seen:
                continue
            seen.add(key)
            pairs.append((name, posting))

        sources = self._sources(pairs, pages)
        source = pages[0][0]

        self._merged[query_key] = _MergedEntry(
            timestamp=timestamp,
            pairs=pairs,
            next_offsets=next_offsets,
            sources=sources,
            source=source,
        )

        return self._result(
            pairs,
            sources,
            source,
            failures,
            language,
            modality,
            freshness_seconds,
            cv_text,
            sort,
            cached=not fetched,
            stale=False,
        )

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

    def _limit_for(self, override: int | None) -> int:
        """Return how many postings one provider contributes to a page.

        The limit of the search wins over the limit of the service (and
        over the environment). A value that is not a positive number is
        ignored: a typo must not empty the list.
        """
        if override is not None and override > 0:
            return override
        return self._per_provider_limit

    def _provider_ttl(self, provider: JobSearchProvider) -> float:
        """Return how long the page of a provider stays cached.

        A provider that declares no TTL of its own uses the global one
        of the service.
        """
        ttl = getattr(provider, "cache_ttl_seconds", None)
        if ttl is None:
            return self._cache_ttl_seconds
        return float(ttl)

    def _budget_used(self, name: str, now: float) -> int:
        """Return how many real requests the provider was asked for."""
        stamps = self._budget.get(name, [])
        window_start = now - BUDGET_WINDOW_SECONDS
        recent = [stamp for stamp in stamps if stamp >= window_start]
        if len(recent) != len(stamps):
            self._budget[name] = recent
        return len(recent)

    def _budget_spend(self, name: str, now: float) -> None:
        """Count one real request against the budget of the provider."""
        self._budget.setdefault(name, []).append(now)

    def _sources(
        self,
        pairs: list[tuple[str, JobPosting]],
        pages: list[tuple[str, list[JobPosting]]],
    ) -> tuple[tuple[str, int], ...]:
        """Return the sources that answered and how many postings each has.

        The order is the order of the chain, so the list reads the way
        the sources are configured.
        """
        counts: dict[str, int] = {}
        for name, _ in pairs:
            counts[name] = counts.get(name, 0) + 1
        answered = {name for name, _ in pages}

        sources: list[tuple[str, int]] = []
        for provider in self._providers:
            name = provider.provider_name
            if name in answered or name in counts:
                sources.append((name, counts.get(name, 0)))
        return tuple(sources)

    def _result(
        self,
        pairs: list[tuple[str, JobPosting]],
        sources: tuple[tuple[str, int], ...],
        source: str,
        failures: list[tuple[str, str]],
        language: str,
        modality: str,
        freshness_seconds: int | None,
        cv_text: str | None,
        sort: str,
        *,
        cached: bool,
        stale: bool,
    ) -> JobSearchResult:
        postings = [posting for _, posting in pairs]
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
                sources=sources,
                failures=tuple(failures),
            )

        # The pre-score is computed here, after the cache lookup, so a
        # ranked list costs no extra provider request. The criteria the
        # board published feed the criteria component of the composite,
        # and the description feeds the requirements — but only when the
        # provider already carried it in the listing.
        prescores = tuple(
            prescore_title(
                posting.title,
                cv_text,
                criteria=posting.criteria,
                description=posting.description,
            )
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
            sources=sources,
            failures=tuple(failures),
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

        # The order of the merge is kept between postings of the same
        # date: the round-robin of the sources decides who is first.
        return sorted(kept, key=_recency_key)


def _recency_key(posting: JobPosting) -> tuple[bool, float]:
    """Newest first; postings without a date go last, order preserved."""
    if posting.posted_at is None:
        return (True, 0.0)
    return (False, -posting.posted_at.timestamp())


__all__ = [
    "DEFAULT_PER_PROVIDER_LIMIT",
    "PER_PROVIDER_LIMIT_ENV",
    "SORT_MATCH",
    "SORT_RECENT",
    "JobSearchResult",
    "JobSearchService",
]
