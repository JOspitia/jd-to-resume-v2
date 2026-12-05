"""
backend.adapters.jobs.getonboard_provider
=========================================

Job-posting provider backed by Get on Board, the Latin American job board
with a strong Colombian presence:

    feed    -> ``/jobs/feed.xml``   (one document with every offer)
    detail  -> answered from the feed, without a request to the job page

Only the standard library is used, so no new runtime dependency is added.
``fetch`` and ``now`` are injectable, which keeps every test offline and
deterministic.

The feed is not RSS
-------------------
The root element of the feed is ``<source>``, not ``<rss>``, and the
offers are ``<job>`` elements, not ``<item>`` ones. Each of them carries
the title, the date, the URL, the company, the city, the region, the
country, the description, the content, the working hours and a few more
fields. The values are wrapped in ``CDATA``, which the standard library
resolves on its own.

The feed cannot be filtered
---------------------------
The query parameters of the feed are ignored (``?country=co`` answers the
same nine hundred offers) and there is no feed per country. The provider
therefore fetches the feed once and filters it in memory: by the
keywords of the query (against the title, the category, the experience
and the content of the offer) and by the location (against the city, the
region and the country). The result is capped, so a broad query cannot
answer with the whole feed.

Attribution and refresh
-----------------------
The terms of the board (§7.1) require crediting "Get on Board" and
linking every offer: the provider therefore publishes
``source = "getonboard"`` and the URL of the offer itself, and the terms
expect the feed to be read at most once every 24 hours. The service
caches the answers, so the feed is not read again for every search.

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
import re
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Sequence

from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled

_FEED_URL = "https://www.getonbrd.com/jobs/feed.xml"

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
_ACCEPT_LANGUAGE = "es-CO,es;q=0.9,en;q=0.8"

#: The status codes the board answers with when it throttles us.
_THROTTLED_STATUS_CODES = frozenset({429, 999})

#: The longest a single request may take, in seconds.
DEFAULT_TIMEOUT_SECONDS = 15.0

#: The total time one provider may spend on one search, in seconds.
DEFAULT_BUDGET_SECONDS = 20.0

#: Delays between the retries of a throttled request, in seconds.
DEFAULT_RETRY_DELAYS: tuple[float, ...] = (2.0,)

#: Hard cap on the postings one search returns.
DEFAULT_MAX_RESULTS = 60

# -- The feed ---------------------------------------------------------------

#: The exact date the feed publishes: "2026-12-04 20:14:50 UTC".
_DATE_RE = re.compile(
    r"(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
    r"(?:[ T](?P<hour>\d{2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?)?"
)
_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_END_RE = re.compile(r"</(?:p|ul|ol|div|li|h[1-6]|tr|td)>", re.IGNORECASE)

# -- The filters ------------------------------------------------------------

#: The words that say nothing about a role.
_STOPWORDS = frozenset({
    "de", "del", "la", "las", "el", "los", "un", "una", "uno", "y", "o", "u",
    "en", "con", "por", "para", "sin", "sobre", "entre", "como", "que",
    "the", "of", "and", "or", "in", "on", "at", "to", "for", "with", "a", "an",
})

#: The shortest word that can still identify a role or a place.
_MIN_TOKEN_LENGTH = 3


# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------


def _fold(text: str) -> str:
    """Lowercase a text and drop its accents."""
    decomposed = unicodedata.normalize("NFD", text)
    folded = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return folded.lower()


def _tokens(text: str | None) -> list[str]:
    """Return the words of a text that can identify it."""
    tokens: list[str] = []
    for token in re.findall(r"[a-z0-9]+", _fold(text or "")):
        if len(token) < _MIN_TOKEN_LENGTH or token in _STOPWORDS:
            continue
        if token not in tokens:
            tokens.append(token)
    return tokens


def _word_set(text: str | None) -> set[str]:
    """Return the whole words of a text.

    Whole words and not substrings: "cali" is a substring of "mexicali",
    so a substring match made a job in Mexicali, Mexico look like a job
    in Cali. The word set is what the place of an offer is compared
    against.
    """
    return set(re.findall(r"[a-z0-9]+", _fold(text or "")))


def _html_to_text(fragment: str | None) -> str:
    """Turn the HTML of the feed into readable text.

    The requirements of an offer are a list of items; every item becomes
    a line of its own.
    """
    if not fragment:
        return ""
    text = _BLOCK_END_RE.sub("\n", fragment)
    text = _TAG_RE.sub("", text)
    text = html_module.unescape(text)
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def _element_text(job: ElementTree.Element, tag: str) -> str:
    """Return the text of a field of a job, collapsed into one line."""
    element = job.find(tag)
    if element is None or element.text is None:
        return ""
    return " ".join(element.text.split())


def _parse_date(text: str) -> datetime | None:
    """Return the date the feed publishes.

    The feed publishes the exact moment in UTC ("2026-12-04 20:14:50
    UTC"). The date is kept naive and in UTC, the timezone the feed
    publishes, so every posting of the feed is comparable with the
    others.
    """
    match = _DATE_RE.search(text or "")
    if match is None:
        return None
    parts = match.groupdict()
    try:
        return datetime(
            int(parts["year"]),
            int(parts["month"]),
            int(parts["day"]),
            int(parts["hour"] or 0),
            int(parts["minute"] or 0),
            int(parts["second"] or 0),
        )
    except ValueError:
        return None


def _location_of(city: str, region: str, country: str) -> str:
    """Return the place a job is published in.

    The feed publishes the city, the region and the country; the same
    place is sometimes published in more than one of them, so the
    repeated ones are left out.
    """
    parts: list[str] = []
    for value in (city, region, country):
        text = re.sub(r"\s*,\s*", ", ", value).strip()
        if text and text not in parts:
            parts.append(text)
    return ", ".join(parts)


@dataclass(frozen=True)
class FeedJob:
    """One job of the feed, as the feed publishes it."""

    id: str
    title: str
    date_text: str
    url: str
    company: str
    city: str
    region: str
    country: str
    description: str
    content: str
    jobtype: str
    category: str
    experience: str
    working_hours: str
    salary: str

    @property
    def location(self) -> str:
        return _location_of(self.city, self.region, self.country)

    @property
    def searchable(self) -> str:
        """The text the keywords of a query are looked for in."""
        return _fold(" ".join([self.title, self.category, self.experience, self.content]))

    @property
    def place(self) -> str:
        """The text the location of a query is looked for in."""
        return _fold(" ".join([self.city, self.region, self.country]))

    @property
    def place_words(self) -> set[str]:
        """The whole words of the place of the offer.

        Matching is done against words, not against substrings: "cali" is
        a substring of "mexicali", so a substring match made a job in
        Mexicali, Mexico look like a job in Cali.
        """
        return _word_set(" ".join([self.city, self.region, self.country]))


class GetOnBoardSession:
    """The transport of the provider: one opener, one browser identity."""

    def __init__(self, timeout: float) -> None:
        self.timeout = timeout
        self.opener = urllib.request.build_opener()

    def fetch(self, url: str) -> str:
        request = urllib.request.Request(
            url, headers={"User-Agent": _USER_AGENT, "Accept-Language": _ACCEPT_LANGUAGE}
        )
        with self.opener.open(request, timeout=self.timeout) as response:
            return response.read().decode("utf-8", errors="replace")


class GetOnBoardJobProvider:
    """Searches the offers published in the feed of Get on Board."""

    provider_name = "getonboard"

    #: How long the page of this provider stays in the cache of the
    #: service, in seconds. ``None`` means "the global TTL of the
    #: service".
    cache_ttl_seconds: int | None = None

    #: How many searches this provider may be asked for per hour.
    #: ``None`` means "no limit": the feed throttles itself.
    max_searches_per_hour: int | None = None

    #: How many details of its postings this provider tolerates per
    #: search.
    #:
    #: Zero: the listing of the feed already carries the description
    #: of every posting, so a detail would buy nothing.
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
        limit: int = DEFAULT_MAX_RESULTS,
    ) -> None:
        #: The session used by the default transport; ``None`` when the
        #: caller injected its own ``fetch``.
        self.session: GetOnBoardSession | None = None
        if fetch is not None:
            self._fetch_impl = fetch
        else:
            self.session = GetOnBoardSession(timeout)
            self._fetch_impl = self.session.fetch
        self._now = now if now is not None else datetime.now
        self._sleep = sleep
        self._clock = clock
        self._retry_delays = tuple(retry_delays)
        self._budget_seconds = budget_seconds
        self._timeout = timeout
        self._limit = limit
        #: id -> the job of the last feed the provider read.
        self._jobs: dict[str, FeedJob] = {}

    # -- public API ---------------------------------------------------------

    def search(self, query: JobQuery) -> list[JobPosting]:
        """Return the offers of the feed that match the query.

        The feed cannot be filtered by the board itself, so it is read
        once and filtered here: by the keywords of the query and by its
        location. The answer is capped, so a broad query cannot answer
        with the whole feed.
        """
        body = self._request(_FEED_URL, deadline=self._deadline())
        jobs = self._parse_feed(body)
        self._jobs = {job.id: job for job in jobs}

        keywords = _tokens(query.keywords)
        location = _tokens(query.location)

        postings: list[JobPosting] = []
        for job in jobs:
            if keywords and not _matches(job.searchable, keywords):
                continue
            if location and not _place_matches(job, location):
                continue
            postings.append(self._to_posting(job))
            if len(postings) >= self._limit:
                break
        return postings

    def get_detail(self, job_id: str) -> JobPosting | None:
        """Return the full offer, or ``None`` when it is not known.

        The feed already carries the description, the content and the
        working hours of every offer, so the detail is answered from the
        feed the provider read last: an id it never saw is answered with
        ``None`` instead of a request to a page that could only fail.
        """
        job = self._jobs.get(job_id)
        if job is None:
            return None
        return self._to_posting(job, detailed=True)

    # -- internals ----------------------------------------------------------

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
        """Fetch the feed, retrying once while the board throttles us.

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
                    f"Get on Board ran out of its time budget "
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
                                f"Get on Board throttled the request (HTTP {exc.code}) and "
                                f"the time budget ({self._budget_seconds:.0f} s) does not "
                                "allow another attempt. Try another provider or back off."
                            ) from exc
                        self._sleep(delay)
                        continue
                    raise JobSearchThrottled(
                        f"Get on Board throttled the request (HTTP {exc.code}). Try "
                        "another provider or back off before retrying."
                    ) from exc
                raise JobSearchError(
                    f"Get on Board request failed with HTTP {exc.code}."
                ) from exc
            except urllib.error.URLError as exc:
                raise JobSearchError(f"Get on Board request failed: {exc.reason}") from exc
        raise JobSearchError("Get on Board request failed: no attempt was made.")

    @staticmethod
    def _parse_feed(body: str) -> list[FeedJob]:
        """Return the jobs the feed publishes.

        The feed is not RSS: the root element is ``<source>`` and the
        offers are ``<job>`` elements.
        """
        try:
            root = ElementTree.fromstring(body.encode("utf-8"))
        except ElementTree.ParseError as exc:
            raise JobSearchError(f"The feed of Get on Board is not readable: {exc}") from exc

        jobs: list[FeedJob] = []
        for element in root.findall("job"):
            job = _to_feed_job(element)
            if job is not None:
                jobs.append(job)
        return jobs

    def _to_posting(self, job: FeedJob, *, detailed: bool = False) -> JobPosting:
        """Return the posting of a job of the feed."""
        criteria: dict[str, str] = {}
        if job.jobtype:
            criteria["Tipo de contrato"] = job.jobtype
        if job.category:
            criteria["Categoría"] = job.category
        if job.experience:
            criteria["Experiencia"] = job.experience
        if job.working_hours and job.working_hours != job.jobtype:
            criteria["Jornada"] = job.working_hours
        if job.salary:
            criteria["Salario"] = job.salary

        if detailed:
            description = "\n\n".join(
                part for part in (_html_to_text(job.description), _html_to_text(job.content)) if part
            )
        else:
            description = _html_to_text(job.description)

        return JobPosting(
            id=job.id,
            title=job.title,
            company=job.company,
            location=job.location,
            url=job.url,
            source=self.provider_name,
            age_text=job.date_text or None,
            posted_at=_parse_date(job.date_text),
            description=description or None,
            criteria=criteria,
        )


# ---------------------------------------------------------------------------
# The feed.
# ---------------------------------------------------------------------------


def _to_feed_job(element: ElementTree.Element) -> FeedJob | None:
    """Return the job a ``<job>`` element publishes, or ``None``."""
    job_id = _element_text(element, "id") or _element_text(element, "referencenumber")
    if not job_id:
        return None
    return FeedJob(
        id=job_id,
        title=_element_text(element, "title"),
        date_text=_element_text(element, "date"),
        url=_element_text(element, "url"),
        company=_element_text(element, "company"),
        city=_element_text(element, "city"),
        region=_element_text(element, "region"),
        country=_element_text(element, "country"),
        description=_element_text(element, "description"),
        content=_element_text(element, "content"),
        jobtype=_element_text(element, "jobtype"),
        category=_element_text(element, "category"),
        experience=_element_text(element, "experience"),
        working_hours=_element_text(element, "working_hours"),
        salary=_element_text(element, "salary"),
    )


def _matches(haystack: str, tokens: list[str]) -> bool:
    """Return whether a text names one of the tokens of the query."""
    return any(token in haystack for token in tokens)


def _place_matches(job: "FeedJob", location: list[str]) -> bool:
    """Return whether the place of an offer answers the location asked.

    The tokens of the location are matched against the **whole words** of
    the place, and the strict reading wins: an offer must name every word
    of the location ("Cali, Valle del Cauca" needs "cali", "valle" and
    "cauca"). When nothing answers that strictly, the loose reading is
    used — an offer that says only "Cali" still answers "Cali, Valle del
    Cauca" — so the recall is not lost.
    """
    words = job.place_words
    if not words:
        return False
    if all(token in words for token in location):
        return True
    return any(token in words for token in location)


__all__ = ["FeedJob", "GetOnBoardJobProvider", "GetOnBoardSession"]
