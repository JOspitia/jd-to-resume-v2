"""
backend.adapters.jobs.buscotrabajo_provider
============================================

Job-posting provider backed by BuscoTrabajo, the aggregator that
publishes the postings of the Colombian boards under one API:

    search  -> ``GET https://buscotrabajo.co/api/v1/jobs?...``
    detail  -> answered from the results of the last search

Only the standard library is used, so no new runtime dependency is added.
``fetch`` and ``now`` are injectable, which keeps every test offline and
deterministic.

No key, and a very small quota
------------------------------
The API needs no key, and its ``robots.txt`` allows its path. The free
sample is what limits it: after a handful of requests the API answers
HTTP 429 with a body that names the exhausted quota
(``rate_limit_exceeded``). The provider answers that with a throttle at
once, so the chain moves on to the next provider instead of retrying a
request that cannot succeed.

The page of the API is three postings long
------------------------------------------
The API caps the page at three postings, but it publishes how many
postings there are (``pagination.total``) and pages through them with
``offset``. The offset of the query is therefore the offset of the
request, and the answer of a page is the answer of the page the caller
asked for.

What the answer carries
-----------------------
Every posting carries its title, its company, its place, the board it
came from, the exact moment it was published, its description, its
requirements, its technologies, its contract, its salary and the links:
the canonical one of the aggregator and the one of the original posting.

Attribution and the original link
---------------------------------
The boards the aggregator carries require the attribution and the link
to their own posting. The provider therefore publishes
``source = "buscotrabajo"``, keeps the board of the posting in
``criteria["Origen"]`` and the canonical link of the aggregator in
``criteria["Enlace original"]``, and links the posting itself to the
original offer (``applicationUrl``): the user lands on the board that
published it, and the aggregator is credited.

What the answer cannot do
--------------------------
The query of the application carries no source, no modality and no
language, so the parameters ``sources``, ``modality`` and ``roles`` of
the API are not sent: the provider does not guess which boards the user
wanted. The city is filtered by the API itself (``cities``), and the
postings of another country are dropped from the answer: the API is
asked for Colombia, but it can answer with a posting of another country.

The freshness of the API
------------------------
The API offers three windows: ``24h``, ``48h`` and ``7d``. A window
the user asked for is mapped to the smallest one that covers it, and a
window of more than two days is the longest one the API offers. A query
without a window sends no window at all.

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
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from datetime import datetime, timezone
from typing import Callable, Sequence

from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled
from domain.job_salary import format_cop_salary

_BASE_URL = "https://buscotrabajo.co/api/v1/jobs"

#: The country the provider searches in.
COUNTRY = "CO"

#: The longest page the API answers with.
DEFAULT_LIMIT = 3

#: The windows of freshness the API offers.
FRESHNESS_24H = "24h"
FRESHNESS_48H = "48h"
FRESHNESS_7D = "7d"

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
_ACCEPT_LANGUAGE = "es-CO,es;q=0.9,en;q=0.8"

#: The status codes the API answers with when it throttles us.
_THROTTLED_STATUS_CODES = frozenset({429})

#: The code the API publishes when the free sample is exhausted.
_RATE_LIMIT_CODE = "rate_limit_exceeded"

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
#: None by default: the 429 of the API means the free sample is gone,
#: and a retry would spend one of the requests that are left.
DEFAULT_RETRY_DELAYS: tuple[float, ...] = ()

# -- The answer of the API --------------------------------------------------

_PUBLISHED_RE = re.compile(
    r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
    r"[T ](?P<hour>\d{2}):(?P<minute>\d{2})"
    r"(?::(?P<second>\d{2})(?:\.(?P<fraction>\d+))?)?"
    r"(?P<zone>Z|[+-]\d{2}:?\d{2})?$"
)


# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------


def _text(value: object) -> str | None:
    """Return a text of the answer, collapsed into one line."""
    if not isinstance(value, str):
        return None
    collapsed = " ".join(value.split())
    return collapsed or None


def _fold(text: str) -> str:
    """Lowercase a text and drop its accents."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").lower()


def _slugify(value: str) -> str:
    """Turn a text into the slug the API uses for it.

    The text is lowercased, its accents are dropped (the API publishes
    "bogota", not "Bogotá"), every run of non-alphanumeric characters
    becomes a dash and the dashes at the edges are removed.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", _fold(value or ""))
    return slug.strip("-")


def _city_slug(location: str | None) -> str:
    """Return the slug of the city a location names.

    The API filters by the city it publishes: "Cali, Valle del Cauca"
    is the city of Cali. The "D.C." of Bogotá is not part of its name.
    """
    if not location:
        return ""
    city = location.split(",")[0].strip()
    city = re.sub(r"\s*\bd\.?\s*c\.?$", "", city, flags=re.IGNORECASE).strip()
    return _slugify(city)


def _freshness_value(seconds: int | None) -> str | None:
    """Return the window of the API that covers the window asked for.

    The API offers three windows: ``24h``, ``48h`` and ``7d``. A window
    of more than two days is the longest one the API offers, and a query
    without a window sends no window at all.
    """
    if seconds is None:
        return None
    if seconds <= 24 * 60 * 60:
        return FRESHNESS_24H
    if seconds <= 48 * 60 * 60:
        return FRESHNESS_48H
    return FRESHNESS_7D


def _published_at(text: str | None) -> datetime | None:
    """Return the moment a posting was published.

    The API publishes the exact moment in UTC ("2026-12-03T17:29:29.355Z").
    The moment is kept naive and in UTC, the way the rest of the
    application keeps the dates of the postings, so every posting of the
    answer is comparable with the others.
    """
    if not text:
        return None
    match = _PUBLISHED_RE.match(text.strip())
    if match is None:
        return None
    parts = match.groupdict()
    try:
        published = datetime(
            int(parts["year"]),
            int(parts["month"]),
            int(parts["day"]),
            int(parts["hour"]),
            int(parts["minute"]),
            int(parts["second"] or 0),
        )
    except ValueError:
        return None

    zone = parts["zone"]
    if zone:
        published = published.replace(tzinfo=timezone.utc)
    return published.replace(tzinfo=None)


def _published_text(published: datetime | None) -> str | None:
    """Return the moment a posting was published, as it is displayed."""
    if published is None:
        return None
    return published.strftime("%Y-%m-%d %H:%M UTC")


def _list_text(value: object) -> str | None:
    """Return the items of a list of the answer as one text."""
    if not isinstance(value, list):
        return None
    items = [text for text in (_text(item) for item in value) if text]
    if not items:
        return None
    return " | ".join(items)


def _salary_text(job: dict) -> str | None:
    """Return the salary of a posting, as the API publishes it.

    The API publishes the salary either as a text (``salaryRaw``) or as
    the two ends of the range. A range of pesos is written the way
    Colombia writes money, the same way the other providers write it.
    """
    raw = _text(job.get("salaryRaw"))
    if raw:
        return raw

    low = job.get("salaryMin")
    high = job.get("salaryMax")
    minimum = int(low) if isinstance(low, (int, float)) and not isinstance(low, bool) else None
    maximum = int(high) if isinstance(high, (int, float)) and not isinstance(high, bool) else None
    if minimum is None and maximum is None:
        return None

    currency = (_text(job.get("salaryCurrency")) or "").upper()
    if currency in ("", "COP"):
        return format_cop_salary((minimum, maximum))
    if minimum is not None and maximum is not None and minimum != maximum:
        return f"{minimum} - {maximum} {currency}".strip()
    return f"{minimum if minimum is not None else maximum} {currency}".strip()


def _load_json(body: str) -> dict:
    """Return the answer of the API as an object."""
    try:
        data = json.loads(body)
    except (TypeError, ValueError) as exc:
        raise JobSearchError(f"The answer of BuscoTrabajo is not readable: {exc}") from exc
    if not isinstance(data, dict):
        raise JobSearchError(
            "The answer of BuscoTrabajo is not readable: it is not an object."
        )
    return data


def _quota_error(data: dict) -> bool:
    """Return whether the answer names the exhausted quota.

    The API answers the exhausted free sample with a body that names
    the reason, even when it answers with a status of success: that
    answer is a throttle, not an empty list.
    """
    error = data.get("error")
    if not isinstance(error, dict):
        return False
    code = _text(error.get("code"))
    if code is None:
        return False
    return code == _RATE_LIMIT_CODE or "rate_limit" in code or "quota" in code


class BuscoTrabajoSession:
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


class BuscoTrabajoJobProvider:
    """Searches the postings the aggregator of BuscoTrabajo publishes."""

    provider_name = "buscotrabajo"

    #: How long the page of this provider stays in the cache of the
    #: service, in seconds. ``None`` means "the global TTL of the
    #: service".
    #:
    #: Half an hour: the free sample of the API answers 429 after a
    #: handful of requests, so a page that was already fetched must not
    #: be fetched again.
    cache_ttl_seconds: int | None = 1800

    #: How many searches this provider may be asked for per hour.
    #:
    #: Ten: the free sample of the API is exhausted after a handful of
    #: requests, and a search of the user must not spend it all.
    max_searches_per_hour: int | None = 10

    #: How many details of its postings this provider tolerates per
    #: search.
    #:
    #: Zero: the listing of the API already carries the description of
    #: every posting, so a detail would buy nothing.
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
        limit: int = DEFAULT_LIMIT,
    ) -> None:
        #: The session used by the default transport; ``None`` when the
        #: caller injected its own ``fetch``.
        self.session: BuscoTrabajoSession | None = None
        if fetch is not None:
            self._fetch_impl = fetch
        else:
            self.session = BuscoTrabajoSession(timeout)
            self._fetch_impl = self.session.fetch
        self._now = now if now is not None else datetime.now
        self._sleep = sleep
        self._clock = clock
        self._retry_delays = tuple(retry_delays)
        self._budget_seconds = budget_seconds
        self._timeout = timeout
        self._limit = limit
        #: job id -> the posting of the last search.
        self._postings: dict[str, JobPosting] = {}
        #: job id -> the description of the posting of the last search.
        self._descriptions: dict[str, str] = {}

    # -- public API ---------------------------------------------------------

    def search(self, query: JobQuery) -> list[JobPosting]:
        """Return the postings the aggregator publishes for the query.

        The API filters by the keywords, by the city and by the window
        of freshness; the postings of another country are dropped from
        the answer.
        """
        body = self._request(self._search_url(query), deadline=self._deadline())
        data = _load_json(body)
        if _quota_error(data):
            raise JobSearchThrottled(
                "BuscoTrabajo answered that the quota of the free sample is exhausted "
                "(rate_limit_exceeded). Try another provider or back off."
            )

        postings: list[JobPosting] = []
        known: dict[str, JobPosting] = {}
        descriptions: dict[str, str] = {}
        seen: set[str] = set()

        for job in _jobs_of(data):
            if not _is_country_of(job, COUNTRY):
                continue
            posting, description = self._to_posting(job)
            if posting is None or posting.id in seen:
                continue
            seen.add(posting.id)
            postings.append(posting)
            known[posting.id] = posting
            if description:
                descriptions[posting.id] = description

        self._postings = known
        self._descriptions = descriptions
        return postings

    def get_detail(self, job_id: str) -> JobPosting | None:
        """Return the full posting, or ``None`` when it is not known.

        The answer of the API already carries the description of every
        posting, so the detail is answered from the search the provider
        did last: an id it never saw is answered with ``None`` instead of
        a request that could only fail.
        """
        posting = self._postings.get(job_id)
        if posting is None:
            return None
        description = self._descriptions.get(job_id)
        if not description:
            return posting
        return replace(posting, description=description)

    # -- internals ----------------------------------------------------------

    def _search_url(self, query: JobQuery) -> str:
        """Return the URL of a search of the API.

        The sources, the modality and the roles are not sent: the query
        of the application carries no such field, and the provider does
        not guess which boards the user asked for.
        """
        params: dict[str, str] = {
            "search": query.keywords,
            "country": COUNTRY,
        }
        city = _city_slug(query.location)
        if city:
            params["cities"] = city
        freshness = _freshness_value(query.freshness_seconds)
        if freshness:
            params["freshness"] = freshness
        params["limit"] = str(self._limit)
        params["offset"] = str(query.start)
        return f"{_BASE_URL}?{urllib.parse.urlencode(params)}"

    def _deadline(self) -> float:
        """The instant the current call has to be finished by."""
        return self._clock() + self._budget_seconds

    def _remaining(self, deadline: float) -> float:
        """The seconds the current call may still spend."""
        return deadline - self._clock()

    def _request(self, url: str, *, deadline: float) -> str:
        """Fetch the answer of the API.

        The free sample of the API is exhausted after a handful of
        requests: the 429 is answered with a throttle at once, so the
        chain moves on to the next provider instead of spending one of
        the requests that are left.
        """
        delays = self._retry_delays
        for attempt in range(len(delays) + 1):
            if self._remaining(deadline) < self._timeout:
                raise JobSearchThrottled(
                    f"BuscoTrabajo ran out of its time budget "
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
                                f"BuscoTrabajo throttled the request (HTTP {exc.code}) and "
                                f"the time budget ({self._budget_seconds:.0f} s) does not "
                                "allow another attempt. Try another provider or back off."
                            ) from exc
                        self._sleep(delay)
                        continue
                    raise JobSearchThrottled(
                        f"BuscoTrabajo throttled the request (HTTP {exc.code}). Try "
                        "another provider or back off before retrying."
                    ) from exc
                raise JobSearchError(
                    f"BuscoTrabajo request failed with HTTP {exc.code}."
                ) from exc
            except urllib.error.URLError as exc:
                raise JobSearchError(
                    f"BuscoTrabajo request failed: {exc.reason}"
                ) from exc
        raise JobSearchError("BuscoTrabajo request failed: no attempt was made.")

    def _to_posting(self, job: dict) -> tuple[JobPosting | None, str | None]:
        """Return the posting of a job of the answer, and its
        description."""
        job_id = _text(job.get("id"))
        title = _text(job.get("title"))
        if not job_id or title is None:
            return None, None

        canonical = _text(job.get("canonicalUrl")) or ""
        application = _text(job.get("applicationUrl")) or ""

        criteria: dict[str, str] = {}
        origin = _text(job.get("source"))
        if origin:
            criteria["Origen"] = origin
        if canonical:
            criteria["Enlace original"] = canonical
        salary = _salary_text(job)
        if salary:
            criteria["Salario"] = salary
        technologies = _list_text(job.get("technologies"))
        if technologies:
            criteria["Tecnologías"] = technologies
        contract = _text(job.get("employmentType"))
        if contract:
            criteria["Tipo de contrato"] = contract
        requirements = _list_text(job.get("requirements"))
        if requirements:
            criteria["Requisitos"] = requirements

        published = _published_at(_text(job.get("publishedAt")))

        posting = JobPosting(
            id=job_id,
            title=title,
            company=_text(job.get("company")) or "",
            location=_text(job.get("location")) or "",
            # The link is the original posting: the boards whose postings
            # the aggregator carries require it.
            url=application or canonical,
            source=self.provider_name,
            age_text=_published_text(published),
            posted_at=published,
            criteria=criteria,
        )
        description = _text(job.get("description"))
        return posting, description


def _jobs_of(data: dict) -> list[dict]:
    """Return the postings the answer carries."""
    jobs = data.get("jobs")
    if not isinstance(jobs, list):
        return []
    return [job for job in jobs if isinstance(job, dict)]


def _is_country_of(job: dict, country: str) -> bool:
    """Return whether a posting is published in the country asked for.

    The API is asked for a country, but it can answer with a posting of
    another one: that posting does not belong to the search.
    """
    published = _text(job.get("country"))
    if published is None:
        # The posting does not say where it is published: nothing
        # contradicts the country that was asked for.
        return True
    return published.strip().upper() == country.upper()


__all__ = [
    "COUNTRY",
    "BuscoTrabajoJobProvider",
    "BuscoTrabajoSession",
]
