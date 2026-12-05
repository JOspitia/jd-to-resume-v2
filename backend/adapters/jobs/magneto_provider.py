"""
backend.adapters.jobs.magneto_provider
======================================

Job-posting provider backed by Magneto365, the Colombian job board:

    search  -> ``/co/trabajos/ofertas-empleo-en-<city>``
    detail  -> ``/co/empleos/<slug>-<id>``

Only the standard library is used, so no new runtime dependency is added.
``fetch`` and ``now`` are injectable, which keeps every test offline and
deterministic.

What the board publishes
------------------------
The listing is rendered by the server: twenty cards per page, each one
with the title and the link of the offer (``<h2><a>``), the company and
the contract type (``<h3>``, separated by a pipe), the salary range (the
first ``<p>`` that starts with a peso sign) and the city (the ``<p>``
that follows it). The page also publishes an ``ItemList`` with the URLs
of the same postings, in the same order, which the provider uses as a
cross-check and as a fallback when a card has no usable link.

What the board does not publish
-------------------------------
The listing publishes **no date**: the "published" span of a card is
empty in the server-rendered HTML (the browser fills it in). The
provider therefore leaves ``age_text`` and ``posted_at`` empty instead of
inventing a date: a posting without a date is kept by the freshness
filter and sorted last, which is the correct behaviour for a source that
does not say how old a posting is.

The search is by city, not by role
----------------------------------
The board has no role in its URLs: its own search box filters the
loaded page in the browser, and the server-side search lives in a query
parameter that its ``robots.txt`` forbids. The provider therefore does
what the browser can do: it reads the cards of the listing and puts the
postings of the role the user asked for first, the rest of the city
after them. The city is never left empty, because the listing of the
board is the freshest thing it publishes for that city.

``robots.txt``
--------------
The board allows the listing path and the pagination parameter
(``Disallow: /*?`` with ``Allow: /*paginator[page]``) and names the
scrapers it blocks. The provider sends a plain browser User-Agent and
never claims to be one of those bots.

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
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import unicodedata
from dataclasses import replace
from datetime import datetime
from typing import Callable, Sequence

from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled
from domain.job_salary import format_cop_salary, normalize_contract, parse_cop_salary
from domain.relative_age import parse_relative_age

_BASE_URL = "https://www.magneto365.com"
_NATIONAL_LISTING = "/co/trabajos/ofertas-empleo"
_CITY_LISTING = "/co/trabajos/ofertas-empleo-en-{slug}"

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

#: The cards the board publishes per page.
DEFAULT_PAGE_SIZE = 20

#: How many pages a single search walks through.
DEFAULT_MAX_PAGES = 4

#: Hard cap on the postings one search returns.
DEFAULT_MAX_RESULTS = 60

# -- The listing page ------------------------------------------------------

_CARD_RE = re.compile(
    r"<article\b(?=[^>]*\brole=[\"']button[\"'])([^>]*)>(.*?)</article>", re.DOTALL
)
_TITLE_LINK_RE = re.compile(r"<h2\b[^>]*>\s*<a\b([^>]*)>(.*?)</a>", re.DOTALL)
_HEADING_RE = re.compile(r"<h3\b[^>]*>(.*?)</h3>", re.DOTALL)
_PARAGRAPH_RE = re.compile(r"<p\b([^>]*)>(.*?)</p>", re.DOTALL)
_SPAN_RE = re.compile(r"<span\b([^>]*)>(.*?)</span>", re.DOTALL)
_HREF_RE = re.compile(r"href=[\"']([^\"']*)[\"']")
_CLASS_RE = re.compile(r"class=[\"']([^\"']*)[\"']")
_JOB_ID_RE = re.compile(r"-(\d+)/?$")
_TAG_RE = re.compile(r"<[^>]+>")
_PUBLISHED_MARKER = "published"

#: The JSON-LD block of the page: the ItemList of the postings.
_LD_JSON_RE = re.compile(
    r"<script\b[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.DOTALL
)

# -- The detail page -------------------------------------------------------

_META_DESCRIPTION_RE = re.compile(
    r"<meta\b[^>]*name=[\"']description[\"'][^>]*content=[\"']([^\"']*)[\"']",
    re.IGNORECASE,
)
_META_DESCRIPTION_REVERSED_RE = re.compile(
    r"<meta\b[^>]*content=[\"']([^\"']*)[\"'][^>]*name=[\"']description[\"']",
    re.IGNORECASE,
)

# -- The role filter -------------------------------------------------------

#: The words that say nothing about a role.
_ROLE_STOPWORDS = frozenset({
    "de", "del", "la", "las", "el", "los", "un", "una", "uno", "y", "o", "u",
    "en", "con", "por", "para", "sin", "sobre", "entre", "como", "que",
    "the", "of", "and", "or", "in", "on", "at", "to", "for", "with", "a", "an",
})

#: The shortest word that can still name a role.
_MIN_TOKEN_LENGTH = 3


# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------


def _one_line(fragment: str | None) -> str | None:
    """Strip tags and collapse every whitespace run into single spaces."""
    if fragment is None:
        return None
    text = html_module.unescape(_TAG_RE.sub(" ", fragment))
    text = " ".join(text.split())
    return text or None


def _fold(text: str) -> str:
    """Lowercase a text and drop its accents."""
    decomposed = unicodedata.normalize("NFD", text)
    folded = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return folded.lower()


def _slugify(value: str) -> str:
    """Turn a text into the slug the board uses for a city.

    The text is lowercased, its accents are dropped (the board publishes
    "disenador", not "diseñador"), every run of non-alphanumeric
    characters becomes a dash and the dashes at the edges are removed.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", _fold(value or ""))
    return slug.strip("-")


def _role_tokens(text: str) -> list[str]:
    """Return the words of a role that can identify it."""
    tokens: list[str] = []
    for token in re.findall(r"[a-z0-9]+", _fold(text or "")):
        if len(token) < _MIN_TOKEN_LENGTH or token in _ROLE_STOPWORDS:
            continue
        if token not in tokens:
            tokens.append(token)
    return tokens


def _listing_urls(body: str) -> list[str]:
    """Return the URLs the page publishes in its JSON-LD ItemList.

    The block is a cross-check, not the primary source: the cards carry
    the data of the postings, the list only the URLs, in the same order.
    """
    for match in _LD_JSON_RE.finditer(body):
        try:
            data = json.loads(match.group(1))
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        elements = data.get("itemListElement")
        if not isinstance(elements, list):
            continue
        urls = [
            element["url"]
            for element in elements
            if isinstance(element, dict) and isinstance(element.get("url"), str)
        ]
        if urls:
            return urls
    return []


class MagnetoSession:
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


class MagnetoJobProvider:
    """Searches the postings published by Magneto365 Colombia."""

    provider_name = "magneto"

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
    #: Zero: the detail page of the board is rendered in the browser
    #: and the server sends nothing beyond the description of the
    #: metadata. A request would buy almost nothing, so it is not
    #: worth the rate limit it costs.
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
        self.session: MagnetoSession | None = None
        if fetch is not None:
            self._fetch_impl = fetch
        else:
            self.session = MagnetoSession(timeout)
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
        #: job id -> the posting of the last search.
        self._postings: dict[str, JobPosting] = {}

    # -- public API ---------------------------------------------------------

    def search(self, query: JobQuery) -> list[JobPosting]:
        """Return the postings of the city the query asks for.

        The board publishes the newest postings of the city; it has no
        role in its URLs, so the postings of the role the user asked for
        come first and the rest of the city follows them.
        """
        base_url = self._listing_url(query)
        tokens = _role_tokens(query.keywords)
        deadline = self._deadline()

        matching: list[JobPosting] = []
        others: list[JobPosting] = []
        known: dict[str, JobPosting] = {}
        seen: set[str] = set()

        for page in range(1, self._max_pages + 1):
            if self._remaining(deadline) < self._timeout:
                # The budget is spent: what was collected is the answer.
                break
            try:
                body = self._request(self._page_url(base_url, page), deadline=deadline)
            except (JobSearchThrottled, JobSearchError):
                if page == 1:
                    raise
                # A failure in a later page does not lose the search.
                break

            cards = _CARD_RE.findall(body)
            if not cards:
                break

            listing_urls = _listing_urls(body)
            fresh = 0
            for index, (_attributes, card) in enumerate(cards):
                posting = self._parse_card(card, listing_urls, index)
                if posting is None or posting.id in seen:
                    continue
                seen.add(posting.id)
                fresh += 1
                known[posting.id] = posting
                if tokens and not _matches_role(posting, tokens):
                    others.append(posting)
                else:
                    matching.append(posting)
                if len(matching) + len(others) >= self._max_results:
                    break

            if fresh == 0:
                # The page repeats the previous one: there is nothing left.
                break
            if len(cards) < self._page_size:
                # A short page is the last page.
                break

        self._postings = known
        return (matching + others)[: self._max_results]

    def get_detail(self, job_id: str) -> JobPosting | None:
        """Return the full posting, or ``None`` when it is not known.

        The detail page of the board is rendered in the browser: the only
        thing the server sends is the description of the offer in the
        metadata of the page. The provider therefore answers with the
        data of the card it already has plus that description, and with
        ``None`` when the page offers nothing: a posting is never
        invented.
        """
        posting = self._postings.get(job_id)
        if posting is None:
            return None

        body = self._request(posting.url, deadline=self._deadline(), allow_404=True)
        if body is None:
            return None

        description = _meta_description(body)
        if not description:
            return None
        return replace(posting, description=description)

    # -- internals ----------------------------------------------------------

    def _listing_url(self, query: JobQuery) -> str:
        """Return the URL of the listing of the city the query asks for."""
        slug = _city_slug(query.location)
        if not slug:
            return f"{_BASE_URL}{_NATIONAL_LISTING}"
        return f"{_BASE_URL}{_CITY_LISTING.format(slug=slug)}"

    @staticmethod
    def _page_url(base_url: str, page: int) -> str:
        """Return the URL of a page of the listing.

        The board paginates with ``?paginator[page]=N``, the parameter
        its ``robots.txt`` allows explicitly.
        """
        if page <= 1:
            return base_url
        return f"{base_url}?paginator[page]={page}"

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
                    f"Magneto ran out of its time budget "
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
                                f"Magneto throttled the request (HTTP {exc.code}) and the "
                                f"time budget ({self._budget_seconds:.0f} s) does not "
                                "allow another attempt. Try another provider or back off."
                            ) from exc
                        self._sleep(delay)
                        continue
                    raise JobSearchThrottled(
                        f"Magneto throttled the request (HTTP {exc.code}). Try "
                        "another provider or back off before retrying."
                    ) from exc
                raise JobSearchError(
                    f"Magneto request failed with HTTP {exc.code}."
                ) from exc
            except urllib.error.URLError as exc:
                raise JobSearchError(f"Magneto request failed: {exc.reason}") from exc
        raise JobSearchError("Magneto request failed: no attempt was made.")

    def _parse_card(
        self,
        card: str,
        listing_urls: list[str],
        index: int,
    ) -> JobPosting | None:
        """Return the posting a card publishes, or ``None``."""
        title_match = _TITLE_LINK_RE.search(card)
        if title_match is None:
            return None

        href = None
        href_match = _HREF_RE.search(title_match.group(1))
        if href_match is not None:
            href = html_module.unescape(href_match.group(1)).strip()
        if not href and index < len(listing_urls):
            # The card has no usable link: the page publishes the URL of
            # the posting in the same order, so the cross-check answers.
            href = listing_urls[index]

        job_id = ""
        if href:
            id_match = _JOB_ID_RE.search(href)
            if id_match is not None:
                job_id = id_match.group(1)
        if not job_id:
            return None

        title = _one_line(title_match.group(2)) or ""
        company, contract_text = _split_heading(card)

        salary_text, city = _salary_and_city(card)

        criteria: dict[str, str] = {}
        if company:
            criteria["Empresa"] = company
        if contract_text:
            criteria["Tipo de contrato"] = normalize_contract(contract_text)
        salary = format_cop_salary(parse_cop_salary(salary_text))
        if salary:
            criteria["Salario"] = salary
        elif salary_text:
            # The board published no amount ("Salario a convenir"): the
            # wording is kept, because it is a fact about the posting.
            criteria["Salario"] = salary_text.rstrip(",; .")

        age_text = _published_age(card)

        return JobPosting(
            id=job_id,
            title=title,
            company=company,
            location=city,
            url=href,
            source=self.provider_name,
            age_text=age_text,
            posted_at=_posted_at(age_text, self._now()),
            criteria=criteria,
        )


# ---------------------------------------------------------------------------
# The card.
# ---------------------------------------------------------------------------


def _city_slug(location: str | None) -> str:
    """Return the slug of the city a location names.

    The board publishes one listing per city ("ofertas-empleo-en-cali",
    "ofertas-empleo-en-anserma-valle-del-cauca"), so the city is the
    first part of the location the user typed: "Cali, Valle del Cauca"
    is the city of Cali. The "D.C." of Bogotá is not part of its name.
    """
    if not location:
        return ""
    city = location.split(",")[0].strip()
    city = re.sub(r"\s*\bd\.?\s*c\.?$", "", city, flags=re.IGNORECASE).strip()
    return _slugify(city)


def _split_heading(card: str) -> tuple[str, str]:
    """Return the company and the contract type a card publishes.

    Both are in the same heading, separated by a pipe:
    "Ara | Término indefinido".
    """
    match = _HEADING_RE.search(card)
    if match is None:
        return "", ""
    heading = _one_line(match.group(1)) or ""
    company, separator, contract = heading.partition("|")
    if not separator:
        return heading, ""
    return company.strip(), contract.strip()


def _salary_and_city(card: str) -> tuple[str, str]:
    """Return the salary and the city a card publishes.

    The salary is the first paragraph that names one (it starts with a
    peso sign, or it says "Salario a convenir"); the city is the
    paragraph that follows it.
    """
    salary = ""
    city = ""
    salary_seen = False
    for _attributes, inner in _PARAGRAPH_RE.findall(card):
        text = _one_line(inner)
        if not text:
            continue
        if not salary_seen:
            if text.startswith("$") or "salario" in text.lower():
                salary = text
                salary_seen = True
            continue
        city = text
        break
    return salary, city


def _published_age(card: str) -> str | None:
    """Return the age a card publishes, when it publishes one.

    The server-rendered card leaves the span empty (the browser fills
    it in), so the age of a listing is unknown: an unknown date is never
    mistaken for a recent one.
    """
    for attributes, inner in _SPAN_RE.findall(card):
        class_match = _CLASS_RE.search(attributes)
        if class_match is None:
            continue
        if _PUBLISHED_MARKER not in class_match.group(1):
            continue
        return _one_line(inner)
    return None


def _posted_at(age_text: str | None, now: datetime) -> datetime | None:
    """Return when a posting was published, when the board says so."""
    if not age_text:
        return None
    delta = parse_relative_age(age_text)
    if delta is None:
        return None
    return now - delta


def _matches_role(posting: JobPosting, tokens: list[str]) -> bool:
    """Return whether a posting is of the role the user asked for.

    The board filters the loaded cards in the browser with its own
    search box; the provider does the same with the title and the
    company of the card.
    """
    haystack = _fold(f"{posting.title} {posting.company}")
    return any(token in haystack for token in tokens)


def _meta_description(body: str) -> str | None:
    """Return the description the metadata of a detail page carries."""
    for pattern in (_META_DESCRIPTION_RE, _META_DESCRIPTION_REVERSED_RE):
        match = pattern.search(body)
        if match is None:
            continue
        text = _one_line(match.group(1))
        if text:
            return text
    return None


__all__ = ["MagnetoJobProvider", "MagnetoSession"]
