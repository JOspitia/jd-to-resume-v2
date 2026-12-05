"""
backend.adapters.jobs.serpapi_provider
======================================

Job-posting provider backed by SerpApi's ``google_jobs`` engine — the
reachable "Google Jobs API":

    search  -> ``GET https://serpapi.com/search?engine=google_jobs&...``
    detail  -> answered from the results of the last search

Only the standard library is used, so no new runtime dependency is added.
``fetch`` and ``now`` are injectable, which keeps every test offline and
deterministic.

There is no official Google Jobs API
------------------------------------
Google publishes no API for its jobs vertical: the postings are part of
the HTML of a search. The API that answers with JSON is SerpApi's
wrapper around that page, and it is the one this provider talks to.

The key is mandatory, and the quota is small
--------------------------------------------
SerpApi answers 401 without a valid key. Its free tier is 250 searches
per month (their published pricing; the next plan costs $25 per month
for 1000). The provider therefore refuses to be built without a key, and
the factory only builds it when ``SERPAPI_API_KEY`` is set: a deployment
without the key behaves exactly as it did before.

Every request spends one search of that quota, so the provider asks for
one page by default and follows the next page only when the answer says
there is one.

What the answer carries
-----------------------
The engine answers with ``job_results``: every posting carries its
title, its company, its place, the HTML of its description, the link to
apply, its age as a relative text ("2 days ago"), its salary and the
date it was published.

The pagination is a token
-------------------------
Google discontinued the ``start`` offset, so the ``next_page_token`` of
the answer is what says where the next page is. The first request still
carries the offset the caller asked for; the requests that follow carry
the token of the previous answer instead.

The age is relative
-------------------
Google publishes the age of a posting as a text ("2 days ago"), not as
a date. The shared parser of the domain turns that text into a delta,
and the date of the posting is the moment of the search minus that
delta. A text the parser does not understand leaves the date unknown: an
unknown date is never mistaken for a recent one.

The description is kept for the detail
--------------------------------------
The result of the engine already carries the whole description, so the
detail of a posting costs no request. The listing does not carry it: the
text of twenty postings would double the size of the answer of the
front for no gain.

The time budget
---------------
The front gives up on a search after 60 s, and the chain of providers
may hold more than one of them. A provider therefore works with an
explicit budget instead of an open-ended backoff:

    timeout      15 s   the longest a single request may take
    budget       20 s   the whole search of one provider

A request is only started when the remaining budget can still cover its
timeout. The worst case of one provider is therefore its budget (20 s),
and the worst case of a chain of two providers is 40 s — under the 60 s
the front waits.

The quota is not retried
------------------------
The 429 of SerpApi means the quota of the month is gone, not that a
burst tripped a limit: a retry two seconds later would spend another
credit and fail the same way. The provider therefore answers the 429
with a throttle at once, and the chain moves on.
"""

from __future__ import annotations

import hashlib
import html as html_module
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from datetime import datetime
from typing import Callable, Sequence

from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled
from domain.relative_age import parse_relative_age

_BASE_URL = "https://serpapi.com/search"

#: The engine of SerpApi that answers with the postings of Google Jobs.
_ENGINE = "google_jobs"

#: The environment variable that holds the API key.
API_KEY_ENV = "SERPAPI_API_KEY"

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

#: The status codes the API answers with when it throttles us.
_THROTTLED_STATUS_CODES = frozenset({429})

#: The longest a single request may take, in seconds.
DEFAULT_TIMEOUT_SECONDS = 15.0

#: The total time one provider may spend on one search, in seconds.
#:
#: It is the cap, not a target: a request is only started when the
#: remaining budget can still cover its timeout. Two providers of a
#: chain answer in 40 s at worst, under the 60 s the front waits.
DEFAULT_BUDGET_SECONDS = 20.0

#: The delays between the retries of a throttled request, in seconds.
#:
#: None by default: the 429 of SerpApi means the quota of the month is
#: gone, and a retry would spend another credit of it.
DEFAULT_RETRY_DELAYS: tuple[float, ...] = ()

#: How many pages of ten postings a single search walks through.
#:
#: Every page spends one search of the quota of the month, so the
#: provider follows one page by default and goes on only when the
#: answer carries the token of the next one.
DEFAULT_MAX_PAGES = 2

#: Hard cap on the postings one search returns.
DEFAULT_MAX_RESULTS = 30

# -- The answer of the engine ------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")
_BREAK_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BLOCK_END_RE = re.compile(
    r"</(?:p|ul|ol|div|li|h[1-6]|tr|td|section|article)\s*>", re.IGNORECASE
)
_ABSOLUTE_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------


def _text(value: object) -> str | None:
    """Return a text of the answer, collapsed into one line."""
    if not isinstance(value, str):
        return None
    collapsed = " ".join(value.split())
    return collapsed or None


def _html_to_text(fragment: str | None) -> str | None:
    """Turn the HTML of a description into readable text.

    The description of the engine is HTML: the paragraphs and the lists
    become lines of their own, and the rest of the markup is dropped.
    """
    if not fragment:
        return None
    text = _BREAK_RE.sub("\n", fragment)
    text = _BLOCK_END_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = html_module.unescape(text)
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = "\n".join(line for line in lines if line)
    return text.strip() or None


def _load_json(body: str) -> dict:
    """Return the answer of the engine as an object."""
    try:
        data = json.loads(body)
    except (TypeError, ValueError) as exc:
        raise JobSearchError(f"The answer of SerpApi is not readable: {exc}") from exc
    if not isinstance(data, dict):
        raise JobSearchError("The answer of SerpApi is not readable: it is not an object.")
    return data


def _job_results(data: dict) -> list[dict]:
    """Return the postings the answer carries."""
    for field in ("job_results", "jobs_results"):
        value = data.get(field)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def _next_page_token(data: dict) -> str | None:
    """Return the token of the next page, when the answer carries one.

    SerpApi publishes it at the top level and inside the block of the
    pagination; both are read, so an answer of either shape pages.
    """
    token = _text(data.get("next_page_token"))
    if token:
        return token
    pagination = data.get("serpapi_pagination")
    if isinstance(pagination, dict):
        return _text(pagination.get("next_page_token"))
    return None


def _detected(result: dict) -> dict:
    """Return the extensions the engine detected in a posting."""
    detected = result.get("detected_extensions")
    if isinstance(detected, dict):
        return detected
    return {}


def _age_text(result: dict) -> str | None:
    """Return the age of a posting, as the engine publishes it.

    The engine publishes it as a relative text ("2 days ago"), at the
    top level and as a detected extension. The absolute date is the
    fallback: it is the only date a result without a relative age has.
    """
    text = _text(result.get("posted_at"))
    if text:
        return text
    text = _text(_detected(result).get("posted_at"))
    if text:
        return text
    return _text(result.get("date_posted"))


def _salary_text(result: dict) -> str | None:
    """Return the salary of a posting, as the engine publishes it."""
    text = _text(result.get("salary"))
    if text:
        return text
    return _text(_detected(result).get("salary"))


def _apply_link(result: dict) -> str:
    """Return the link to apply to a posting.

    The link to apply is the one of the board that published the
    posting: the boards require the link to their own posting.
    """
    for field in ("apply_link", "source_link", "share_link"):
        link = _text(result.get(field))
        if link:
            return link
    options = result.get("apply_options")
    if isinstance(options, list):
        for option in options:
            if isinstance(option, dict):
                link = _text(option.get("link"))
                if link:
                    return link
    return ""


def _job_id(result: dict) -> str:
    """Return the id of a posting.

    The engine gives one to every posting. When it does not, an id
    derived from the data of the posting is built, so the same posting
    keeps the same id in the listing and in the detail.
    """
    for field in ("job_id", "id", "jobId"):
        value = _text(result.get(field))
        if value:
            return value
    seed = "|".join(
        _text(result.get(field)) or ""
        for field in ("title", "company_name", "location")
    )
    digest = hashlib.sha1(f"{seed}|{_apply_link(result)}".encode("utf-8")).hexdigest()
    return digest[:16]


def _absolute_date(text: str | None) -> datetime | None:
    """Return the date a posting publishes, when it publishes one."""
    if not text:
        return None
    match = _ABSOLUTE_DATE_RE.match(text.strip())
    if match is None:
        return None
    try:
        return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _posted_at(result: dict, now: datetime) -> datetime | None:
    """Return when a posting was published.

    The relative age is turned into a date with the shared parser of the
    domain. A text the parser does not understand leaves the date
    unknown: an unknown date is never mistaken for a recent one.
    """
    age_text = _text(result.get("posted_at")) or _text(_detected(result).get("posted_at"))
    if age_text:
        delta = parse_relative_age(age_text)
        if delta is not None:
            return now - delta
    return _absolute_date(_text(result.get("date_posted")))


class SerpApiSession:
    """The transport of the provider: one opener, one browser identity."""

    def __init__(self, timeout: float) -> None:
        self.timeout = timeout
        self.opener = urllib.request.build_opener()

    def fetch(self, url: str) -> str:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
        )
        with self.opener.open(request, timeout=self.timeout) as response:
            return response.read().decode("utf-8", errors="replace")


class SerpApiJobProvider:
    """Searches the postings of Google Jobs through SerpApi."""

    provider_name = "serpapi"

    #: How long the page of this provider stays in the cache of the
    #: service, in seconds. ``None`` means "the global TTL of the
    #: service".
    #:
    #: Half an hour: every request of this provider spends one credit
    #: of the quota of the month (250 free searches), so a page that was
    #: already paid for must not be paid for again.
    cache_ttl_seconds: int | None = 1800

    #: How many searches this provider may be asked for per hour.
    #:
    #: Twenty: the free tier is 250 searches per *month*, and a stray
    #: loop must not eat it in an afternoon.
    max_searches_per_hour: int | None = 20

    #: How many details of its postings this provider tolerates per
    #: search.
    #:
    #: Zero: the listing already carries the description of every
    #: posting, so a detail would buy nothing — and every request of
    #: this provider spends a credit of the month.
    detail_fetch_budget: int = 0

    def __init__(
        self,
        api_key: str | None = None,
        fetch: Callable[[str], str] | None = None,
        now: Callable[[], datetime] | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        retry_delays: Sequence[float] = DEFAULT_RETRY_DELAYS,
        budget_seconds: float = DEFAULT_BUDGET_SECONDS,
        max_pages: int = DEFAULT_MAX_PAGES,
        max_results: int = DEFAULT_MAX_RESULTS,
    ) -> None:
        key = api_key if api_key is not None else os.getenv(API_KEY_ENV, "")
        key = (key or "").strip()
        if not key:
            raise ValueError(
                f"{API_KEY_ENV} is not set: SerpApi needs an API key even for its free "
                "tier (250 searches per month). Set it in the environment or pass "
                "api_key=... to the provider."
            )
        self._api_key = key
        #: The session used by the default transport; ``None`` when the
        #: caller injected its own ``fetch``.
        self.session: SerpApiSession | None = None
        if fetch is not None:
            self._fetch_impl = fetch
        else:
            self.session = SerpApiSession(timeout)
            self._fetch_impl = self.session.fetch
        self._now = now if now is not None else datetime.now
        self._sleep = sleep
        self._clock = clock
        self._retry_delays = tuple(retry_delays)
        self._budget_seconds = budget_seconds
        self._timeout = timeout
        self._max_pages = max_pages
        self._max_results = max_results
        #: job id -> the posting of the last search.
        self._postings: dict[str, JobPosting] = {}
        #: job id -> the description of the posting of the last search.
        self._descriptions: dict[str, str] = {}

    # -- public API ---------------------------------------------------------

    def search(self, query: JobQuery) -> list[JobPosting]:
        """Return the postings of Google Jobs that answer the query.

        The engine filters by the query and by the location itself. The
        pages are walked while the answer carries the token of the next
        one, and every page spends one search of the quota of the month.
        """
        deadline = self._deadline()
        now = self._now()

        postings: list[JobPosting] = []
        known: dict[str, JobPosting] = {}
        descriptions: dict[str, str] = {}
        seen: set[str] = set()
        token: str | None = None

        for page in range(self._max_pages):
            if self._remaining(deadline) < self._timeout:
                # The budget is spent: what was collected is the answer.
                break
            url = self._search_url(
                query,
                start=query.start if page == 0 else None,
                next_page_token=token,
            )
            data = _load_json(self._request(url, deadline=deadline))

            for result in _job_results(data):
                posting, description = self._to_posting(result, now)
                if posting is None or posting.id in seen:
                    continue
                seen.add(posting.id)
                postings.append(posting)
                known[posting.id] = posting
                if description:
                    descriptions[posting.id] = description
                if len(postings) >= self._max_results:
                    break

            token = _next_page_token(data)
            if token is None or len(postings) >= self._max_results:
                break

        self._postings = known
        self._descriptions = descriptions
        return postings

    def get_detail(self, job_id: str) -> JobPosting | None:
        """Return the full posting, or ``None`` when it is not known.

        The result of the engine already carries the description, so the
        detail is answered from the search the provider did last: an id
        it never saw is answered with ``None`` instead of a request to a
        page that could only fail.
        """
        posting = self._postings.get(job_id)
        if posting is None:
            return None
        description = self._descriptions.get(job_id)
        if not description:
            return posting
        return replace(posting, description=description)

    # -- internals ----------------------------------------------------------

    def _search_url(
        self,
        query: JobQuery,
        *,
        start: int | None,
        next_page_token: str | None,
    ) -> str:
        """Return the URL of a search of the engine.

        The offset the caller asked for travels in ``start``; the pages
        that follow travel with the token of the previous answer, because
        Google discontinued the offset.
        """
        params: dict[str, str] = {
            "api_key": self._api_key,
            "engine": _ENGINE,
            "q": query.keywords,
        }
        if query.location:
            params["location"] = query.location
        if start is not None:
            params["start"] = str(start)
        if next_page_token:
            params["next_page_token"] = next_page_token
        return f"{_BASE_URL}?{urllib.parse.urlencode(params)}"

    def _deadline(self) -> float:
        """The instant the current call has to be finished by."""
        return self._clock() + self._budget_seconds

    def _remaining(self, deadline: float) -> float:
        """The seconds the current call may still spend."""
        return deadline - self._clock()

    def _request(self, url: str, *, deadline: float) -> str:
        """Fetch the answer of the engine.

        The 429 of SerpApi means the quota of the month is gone: it is
        answered with a throttle at once, so the chain moves on to the
        next provider instead of spending another credit of a quota that
        is already exhausted.
        """
        delays = self._retry_delays
        for attempt in range(len(delays) + 1):
            if self._remaining(deadline) < self._timeout:
                raise JobSearchThrottled(
                    f"SerpApi ran out of its time budget "
                    f"({self._budget_seconds:.0f} s) before the request could "
                    "start. Try another provider or back off."
                )
            try:
                return self._fetch_impl(url)
            except urllib.error.HTTPError as exc:
                if exc.code in _THROTTLED_STATUS_CODES:
                    if attempt < len(delays):
                        delay = delays[attempt]
                        if self._remaining(deadline) < delay + self._timeout:
                            raise JobSearchThrottled(
                                f"SerpApi throttled the request (HTTP {exc.code}) and the "
                                f"time budget ({self._budget_seconds:.0f} s) does not "
                                "allow another attempt. Try another provider or back off."
                            ) from exc
                        self._sleep(delay)
                        continue
                    raise JobSearchThrottled(
                        f"SerpApi throttled the request (HTTP {exc.code}). Try "
                        "another provider or back off before retrying."
                    ) from exc
                raise JobSearchError(
                    f"SerpApi request failed with HTTP {exc.code}."
                ) from exc
            except urllib.error.URLError as exc:
                raise JobSearchError(f"SerpApi request failed: {exc.reason}") from exc
        raise JobSearchError("SerpApi request failed: no attempt was made.")

    def _to_posting(
        self, result: dict, now: datetime
    ) -> tuple[JobPosting | None, str | None]:
        """Return the posting of a result of the engine, and its
        description."""
        title = _text(result.get("title"))
        if title is None:
            return None, None

        company = _text(result.get("company_name")) or ""
        location = _text(result.get("location")) or ""
        age_text = _age_text(result)

        criteria: dict[str, str] = {}
        salary = _salary_text(result)
        if salary:
            criteria["Salario"] = salary
        detected = _detected(result)
        schedule = _text(detected.get("schedule_type"))
        if schedule:
            criteria["Tipo de contrato"] = schedule
        if detected.get("work_from_home") is True:
            criteria["Modalidad"] = "Remoto"

        description = _html_to_text(
            _text(result.get("job_description")) or _text(result.get("description"))
        )

        posting = JobPosting(
            id=_job_id(result),
            title=title,
            company=company,
            location=location,
            url=_apply_link(result),
            source=self.provider_name,
            age_text=age_text,
            posted_at=_posted_at(result, now),
            criteria=criteria,
        )
        return posting, description


__all__ = ["API_KEY_ENV", "SerpApiJobProvider", "SerpApiSession"]
