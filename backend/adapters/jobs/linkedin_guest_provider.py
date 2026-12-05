"""
backend.adapters.jobs.linkedin_guest_provider
=============================================

Job-posting provider backed by LinkedIn's public guest endpoints, which
need no login and no API key:

    * search  -> ``/jobs-guest/jobs/api/seeMoreJobPostings/search``
    * detail  -> ``/jobs-guest/jobs/api/jobPosting/{id}``

Only the standard library is used, so no new runtime dependency is added.
``fetch`` and ``now`` are injectable, which keeps every test offline and
deterministic.

LinkedIn throttles these endpoints aggressively (HTTP 429 after a handful
of requests from one IP), so callers must cache results and space out
requests; this adapter maps the throttling status codes to
:class:`~domain.job_posting.JobSearchThrottled` instead of pretending the
search returned nothing. Three habits keep the throttling at bay:

* **Retry with backoff.** A throttled request is retried **once**, with a
  short delay, before the error travels: a burst can trip the limit
  momentarily. A 429 means "slow down", and the recovery (the next
  provider of the chain, the cached entry, the 503 with the real
  cause) lives one layer up: blocking here would keep that recovery
  from ever running.
* **One session.** Every request goes through the same opener and the
  same cookie jar, so the requests look like one browser, not like a
  brand new client on every call.
* **Clean pagination.** Results are deduplicated by job id, a short or
  empty page ends the walk, and the total is capped.

The time budget
---------------
The front gives up on a search after 60 s, and the chain of providers
may hold more than one of them. A provider therefore works with an
explicit budget instead of an open-ended backoff:

    timeout      15 s   the longest a single request may take
    retry delay   2 s   one short retry, for a burst that tripped the
                         limit momentarily
    budget       20 s   the whole search of one provider

A request is only started when the remaining budget can still cover its
timeout, and a retry is only taken when it can cover the delay and one
more request. The worst case of one provider is therefore its budget
(20 s), and the worst case of a chain of two providers is 40 s — under
the 60 s the front waits.
"""

from __future__ import annotations

import html as html_module
import http.cookiejar
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Callable, Sequence

from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled
from domain.relative_age import parse_relative_age

_BASE_URL = "https://www.linkedin.com/jobs-guest/jobs/api"
_SEARCH_URL = f"{_BASE_URL}/seeMoreJobPostings/search"
_DETAIL_URL = f"{_BASE_URL}/jobPosting"
_PUBLIC_JOB_URL = "https://www.linkedin.com/jobs/view/{job_id}"

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
_ACCEPT_LANGUAGE = "es-ES,es;q=0.9,en;q=0.8"

_THROTTLED_STATUS_CODES = frozenset({429, 999})

#: Delays between the retries of a throttled request, in seconds.
#:
#: One short retry and no more: a longer backoff would hold the
#: request longer than the front is willing to wait, and the recovery
#: of a throttled board lives in the service, not in the adapter.
DEFAULT_RETRY_DELAYS: tuple[float, ...] = (2.0,)

#: The longest a single request may take, in seconds.
DEFAULT_TIMEOUT_SECONDS = 15.0

#: The total time one provider may spend on one search, in seconds.
#:
#: It is the cap, not a target: a request is only started when the
#: remaining budget can still cover its timeout. Two providers of a
#: chain answer in 40 s at worst, under the 60 s the front waits.
DEFAULT_BUDGET_SECONDS = 20.0

#: Cards the guest search endpoint returns per page.
DEFAULT_PAGE_SIZE = 10

#: How many pages a single search walks through.
DEFAULT_MAX_PAGES = 3

#: Hard cap on the postings one search returns.
DEFAULT_MAX_RESULTS = 30

_CARD_RE = re.compile(r"<li\b.*?</li>", re.DOTALL)
_JOB_ID_RE = re.compile(r'data-entity-urn="urn:li:jobPosting:(\d+)"')
_TITLE_RE = re.compile(r'class="base-search-card__title"[^>]*>(.*?)</h3>', re.DOTALL)
_COMPANY_RE = re.compile(r'class="base-search-card__subtitle"[^>]*>(.*?)</h4>', re.DOTALL)
_LOCATION_RE = re.compile(r'class="job-search-card__location"[^>]*>(.*?)</span>', re.DOTALL)
_CARD_LINK_RE = re.compile(r'class="base-card__full-link[^"]*"[^>]*href="([^"]+)"', re.DOTALL)
_TIME_RE = re.compile(r"<time\b([^>]*)>(.*?)</time>", re.DOTALL)
_DATETIME_ATTR_RE = re.compile(r'datetime="([^"]+)"')

_DETAIL_TITLE_RE = re.compile(r'class="top-card-layout__title[^"]*"[^>]*>(.*?)</h2>', re.DOTALL)
_DETAIL_COMPANY_RE = re.compile(
    r'class="topcard__org-name-link[^"]*"[^>]*>(.*?)</a>', re.DOTALL
)
_DETAIL_LOCATION_RE = re.compile(
    r'class="topcard__flavor topcard__flavor--bullet"[^>]*>(.*?)</span>', re.DOTALL
)
_DETAIL_AGE_RE = re.compile(r'class="posted-time-ago__text[^"]*"[^>]*>(.*?)</span>', re.DOTALL)
_DETAIL_AGE_TAG_RE = re.compile(r"<[^>]*posted-time-ago__text[^>]*>", re.DOTALL)
_DETAIL_APPLICANTS_RE = re.compile(
    r'class="num-applicants__caption"[^>]*>(.*?)</figcaption>', re.DOTALL
)
_DETAIL_LINK_RE = re.compile(r'class="topcard__link"[^>]*href="([^"]+)"', re.DOTALL)
_DESCRIPTION_OPEN_RE = re.compile(
    r'<div[^>]*class="show-more-less-html__markup[^"]*"[^>]*>', re.DOTALL
)
_DIV_TAG_RE = re.compile(r"<(/?)div\b[^>]*>", re.DOTALL)
_CRITERIA_HEADER_RE = re.compile(
    r'class="description__job-criteria-subheader"[^>]*>(.*?)</h3>', re.DOTALL
)
_CRITERIA_VALUE_RE = re.compile(
    r'class="description__job-criteria-text[^"]*"[^>]*>(.*?)</span>', re.DOTALL
)

_BREAK_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BLOCK_END_RE = re.compile(r"</(?:p|div|li|ul|ol|section|h[1-6])\s*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")


def _one_line(fragment: str | None) -> str | None:
    """Strip tags and collapse every whitespace run into single spaces."""
    if fragment is None:
        return None
    text = html_module.unescape(_TAG_RE.sub(" ", fragment))
    text = " ".join(text.split())
    return text or None


def _block_text(fragment: str | None) -> str | None:
    """Strip tags keeping block structure as newlines (job descriptions)."""
    if fragment is None:
        return None
    text = _BREAK_TAG_RE.sub("\n", fragment)
    text = _BLOCK_END_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = html_module.unescape(text)
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = "\n".join(line for line in lines if line)
    return text.strip() or None


def _first(pattern: re.Pattern[str], body: str) -> str | None:
    match = pattern.search(body)
    return match.group(1) if match else None


def _element_inner(body: str, open_tag: re.Pattern[str]) -> str | None:
    """Return the inner HTML of the first ``<div>`` matching ``open_tag``.

    A depth scan is used instead of a non-greedy regex because job
    descriptions nest ``<div>`` elements.
    """
    match = open_tag.search(body)
    if match is None:
        return None
    start = match.end()
    depth = 1
    for tag in _DIV_TAG_RE.finditer(body, start):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            return body[start : tag.start()]
    return body[start:]


def _naive(value: datetime) -> datetime:
    """Drop the timezone so every provider's dates stay comparable.

    An aware datetime is first moved to the local timezone: the rest of
    the application works with naive local times.
    """
    if value.tzinfo is not None:
        value = value.astimezone().replace(tzinfo=None)
    return value


def _parse_datetime(value: str | None) -> datetime | None:
    """Parse the ``datetime`` attribute of a ``<time>`` element.

    ``None`` means the attribute is missing or unreadable: the caller
    then falls back to the relative age text.
    """
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return _naive(datetime.fromisoformat(text))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _resolve_posted_at(age_text: str | None, date_attr: str | None, now: datetime) -> datetime | None:
    """Return when a posting was published.

    The exact date wins over the relative text: the board writes
    "Hace 2 días" for a posting of two days ago *and* for one of three
    days ago, while the ``datetime`` attribute carries the real day. The
    relative text is only the fallback, for when the board publishes no
    date at all.
    """
    exact = _parse_datetime(date_attr)
    if exact is not None:
        return exact
    delta = parse_relative_age(age_text)
    if delta is not None:
        return now - delta
    return None


def _detail_date_attr(body: str) -> str | None:
    """Return the exact date of a detail page, when the markup carries one.

    The top card of the detail page renders the age in a
    ``posted-time-ago__text`` element; some layouts put the exact date in
    a ``datetime`` attribute of that element, others in a ``<time>``
    element next to it.
    """
    tag = _DETAIL_AGE_TAG_RE.search(body)
    if tag is not None:
        match = _DATETIME_ATTR_RE.search(tag.group(0))
        if match is not None:
            return match.group(1)

    time_match = _TIME_RE.search(body)
    if time_match is not None:
        match = _DATETIME_ATTR_RE.search(time_match.group(1))
        if match is not None:
            return match.group(1)
    return None


def _encode_params(params: list[tuple[str, str]]) -> str:
    """Percent-encode every value, spaces included (``%20``, not ``+``)."""
    return "&".join(
        f"{urllib.parse.quote(key, safe='')}={urllib.parse.quote(value, safe='')}"
        for key, value in params
    )


class LinkedInSession:
    """One opener with one cookie jar, reused by every request.

    A fresh ``Request`` per call makes every request look like a brand
    new client, which the board answers with a 429 sooner or later.
    Keeping the cookie jar alive lets the guest session cookie travel
    with the requests, so the session looks like one browser.
    """

    def __init__(self, timeout: float) -> None:
        self.timeout = timeout
        self.cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookie_jar)
        )

    def fetch(self, url: str) -> str:
        request = urllib.request.Request(
            url, headers={"User-Agent": _USER_AGENT, "Accept-Language": _ACCEPT_LANGUAGE}
        )
        with self.opener.open(request, timeout=self.timeout) as response:
            return response.read().decode("utf-8", errors="replace")


class LinkedInGuestJobProvider:
    """Searches LinkedIn postings through the public guest endpoints."""

    provider_name = "linkedin_guest"

    #: How long the page of this provider stays in the cache of the
    #: service, in seconds. ``None`` means "the global TTL of the
    #: service".
    cache_ttl_seconds: int | None = None

    #: How many searches this provider may be asked for per hour.
    #: ``None`` means "no limit": the board throttles itself.
    max_searches_per_hour: int | None = None

    #: How many details of its postings this provider tolerates per
    #: search.
    #:
    #: Zero: the guest endpoints throttle hard. After a thirty-posting
    #: search the board answers 429 on the *third* detail call, so a
    #: detail of a whole list would cost the searches that come after
    #: it. The description is therefore not read here: the score of a
    #: LinkedIn posting is measured from its title and its criteria.
    detail_fetch_budget: int = 0

    def __init__(
        self,
        fetch: Callable[[str], str] | None = None,
        now: Callable[[], datetime] | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        retry_delays: Sequence[float] = DEFAULT_RETRY_DELAYS,
        budget_seconds: float = DEFAULT_BUDGET_SECONDS,
        page_size: int = DEFAULT_PAGE_SIZE,
        max_pages: int = DEFAULT_MAX_PAGES,
        max_results: int = DEFAULT_MAX_RESULTS,
    ) -> None:
        #: The session used by the default transport; ``None`` when the
        #: caller injected its own ``fetch``.
        self.session: LinkedInSession | None = None
        if fetch is not None:
            self._fetch_impl = fetch
        else:
            self.session = LinkedInSession(timeout)
            self._fetch_impl = self.session.fetch
        self._now = now if now is not None else datetime.now
        self._sleep = sleep
        self._clock = clock
        self._retry_delays = tuple(retry_delays)
        self._budget_seconds = budget_seconds
        self._timeout = timeout
        self._page_size = page_size
        self._max_pages = max_pages
        self._max_results = max_results

    # -- public API ---------------------------------------------------------

    def search(self, query: JobQuery) -> list[JobPosting]:
        """Return the postings of a search, walking the pages in order.

        The walk stops when a page is short, when a page repeats what the
        previous one already had, or when the cap is reached. A failure
        in a *later* page does not lose the search: what was collected is
        returned. Only a failure in the first page is an error.
        """
        postings: list[JobPosting] = []
        seen: set[str] = set()
        now = self._now()
        offset = query.start
        deadline = self._deadline()

        for page in range(self._max_pages):
            if self._remaining(deadline) < self._timeout:
                # The budget is spent: what was collected is the answer.
                # A request that could take the whole timeout would blow
                # the budget, and the front would give up first.
                break
            try:
                body = self._request(self._search_url(query, offset), deadline=deadline)
            except (JobSearchThrottled, JobSearchError):
                if page == 0:
                    raise
                break

            cards = _CARD_RE.findall(body)
            if not cards:
                break

            added = 0
            for card in cards:
                posting = self._parse_card(card, now)
                if posting is None or posting.id in seen:
                    continue
                seen.add(posting.id)
                postings.append(posting)
                added += 1
                if len(postings) >= self._max_results:
                    return postings

            if added == 0:
                # The page repeated the previous one: there is nothing left.
                break
            if len(cards) < self._page_size:
                # A short page is the last page.
                break
            offset += len(cards)

        return postings

    def get_detail(self, job_id: str) -> JobPosting | None:
        body = self._request(
            f"{_DETAIL_URL}/{urllib.parse.quote(job_id, safe='')}",
            deadline=self._deadline(),
            allow_404=True,
        )
        if body is None:
            return None

        title = _one_line(_first(_DETAIL_TITLE_RE, body))
        if not title:
            return None

        age_text = _one_line(_first(_DETAIL_AGE_RE, body))
        link = _first(_DETAIL_LINK_RE, body)

        return JobPosting(
            id=job_id,
            title=title,
            company=_one_line(_first(_DETAIL_COMPANY_RE, body)) or "",
            location=_one_line(_first(_DETAIL_LOCATION_RE, body)) or "",
            url=html_module.unescape(link) if link else _PUBLIC_JOB_URL.format(job_id=job_id),
            source=self.provider_name,
            age_text=age_text,
            posted_at=_resolve_posted_at(age_text, _detail_date_attr(body), self._now()),
            description=_block_text(_element_inner(body, _DESCRIPTION_OPEN_RE)),
            criteria=self._parse_criteria(body),
            applicants_text=_one_line(_first(_DETAIL_APPLICANTS_RE, body)),
        )

    # -- internals ----------------------------------------------------------

    def _search_url(self, query: JobQuery, offset: int) -> str:
        params: list[tuple[str, str]] = [("keywords", query.keywords)]
        if query.location:
            params.append(("location", query.location))
        params.append(("start", str(offset)))
        if query.freshness_seconds:
            params.append(("f_TPR", f"r{query.freshness_seconds}"))
        return f"{_SEARCH_URL}?{_encode_params(params)}"

    def _deadline(self) -> float:
        """The instant the current call has to be finished by."""
        return self._clock() + self._budget_seconds

    def _remaining(self, deadline: float) -> float:
        """The seconds the current call may still spend."""
        return deadline - self._clock()

    def _request(
        self,
        url: str,
        *,
        deadline: float,
        allow_404: bool = False,
    ) -> str | None:
        """Fetch a page, retrying once while the board throttles us.

        The board answers 429 to a burst of requests. The request is
        retried once, with a short delay, and only when the remaining
        budget can still cover the delay and one more request: the front
        gives up after 60 s, and a throttled board must be handed over
        to the next provider of the chain at once.
        """
        delays = self._retry_delays
        for attempt in range(len(delays) + 1):
            if self._remaining(deadline) < self._timeout:
                raise JobSearchThrottled(
                    f"LinkedIn ran out of its time budget "
                    f"({self._budget_seconds:.0f} s) before the request could "
                    "start. Try another provider or back off."
                )
            try:
                return self._fetch_impl(url)
            except urllib.error.HTTPError as exc:
                if allow_404 and exc.code == 404:
                    return None
                if exc.code in _THROTTLED_STATUS_CODES:
                    if attempt < len(delays):
                        delay = delays[attempt]
                        if self._remaining(deadline) < delay + self._timeout:
                            raise JobSearchThrottled(
                                f"LinkedIn throttled the request (HTTP {exc.code}) and the "
                                f"time budget ({self._budget_seconds:.0f} s) does not allow "
                                "another attempt. Try another provider or back off."
                            ) from exc
                        self._sleep(delay)
                        continue
                    raise JobSearchThrottled(
                        f"LinkedIn throttled the request (HTTP {exc.code}). Try "
                        "another provider or back off before retrying."
                    ) from exc
                raise JobSearchError(f"LinkedIn request failed with HTTP {exc.code}.") from exc
            except urllib.error.URLError as exc:
                raise JobSearchError(f"LinkedIn request failed: {exc.reason}") from exc
        raise JobSearchError("LinkedIn request failed: no attempt was made.")

    def _parse_card(self, card: str, now: datetime) -> JobPosting | None:
        id_match = _JOB_ID_RE.search(card)
        if id_match is None:
            return None

        time_match = _TIME_RE.search(card)
        age_text = _one_line(time_match.group(2)) if time_match else None
        date_attr = None
        if time_match is not None:
            attr_match = _DATETIME_ATTR_RE.search(time_match.group(1))
            date_attr = attr_match.group(1) if attr_match else None

        link = _first(_CARD_LINK_RE, card)

        return JobPosting(
            id=id_match.group(1),
            title=_one_line(_first(_TITLE_RE, card)) or "",
            company=_one_line(_first(_COMPANY_RE, card)) or "",
            location=_one_line(_first(_LOCATION_RE, card)) or "",
            url=html_module.unescape(link) if link else _PUBLIC_JOB_URL.format(job_id=id_match.group(1)),
            source=self.provider_name,
            age_text=age_text,
            posted_at=_resolve_posted_at(age_text, date_attr, now),
        )

    @staticmethod
    def _parse_criteria(body: str) -> dict[str, str]:
        headers = _CRITERIA_HEADER_RE.findall(body)
        values = _CRITERIA_VALUE_RE.findall(body)
        criteria: dict[str, str] = {}
        for header, value in zip(headers, values):
            key = _one_line(header)
            text = _one_line(value)
            if key and text:
                criteria[key] = text
        return criteria


__all__ = ["LinkedInGuestJobProvider", "LinkedInSession"]
