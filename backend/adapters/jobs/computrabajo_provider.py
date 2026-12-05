"""
backend.adapters.jobs.computrabajo_provider
=============================================

Job-posting provider backed by Computrabajo Colombia, the board the
Colombian market uses most:

    search  -> ``/trabajo-de-<role>-en-<city>``
    detail  -> ``/ofertas-de-trabajo/oferta-de-trabajo-de-<slug>-<id>``

Only the standard library is used, so no new runtime dependency is added.
``fetch`` and ``now`` are injectable, which keeps every test offline and
deterministic.

The detail URL cannot be derived from the offer id: the slug of the
offer is part of its URL. The provider therefore remembers the URLs of
the cards of its last search and resolves a detail from the URL it
already has. An unknown id is answered with ``None`` instead of a
request to a URL that could only fail.

What the board does not publish
-------------------------------
The search page carries no pagination parameter and no freshness
filter: the list is the offers of the city, newest first. The freshness
window is applied by the service, on the dates the provider resolved.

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
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Callable, Sequence

from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled
from domain.relative_age import parse_relative_age

_BASE_URL = "https://co.computrabajo.com"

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
#:
#: It is the cap, not a target: a request is only started when the
#: remaining budget can still cover its timeout. Two providers of a
#: chain answer in 40 s at worst, under the 60 s the front waits.
DEFAULT_BUDGET_SECONDS = 20.0

#: Delays between the retries of a throttled request, in seconds.
#:
#: One short retry and no more: a longer backoff would hold the
#: request longer than the front is willing to wait, and the recovery
#: of a throttled board lives in the service, not in the adapter.
DEFAULT_RETRY_DELAYS: tuple[float, ...] = (2.0,)

#: Hard cap on the postings one search returns.
DEFAULT_MAX_RESULTS = 60

# -- The search page --------------------------------------------------------

_CARD_RE = re.compile(
    r"<article\b(?=[^>]*\bbox_offer\b)([^>]*)>(.*?)</article>", re.DOTALL
)
_DATA_ID_RE = re.compile(r"data-id=['\"]([^'\"]+)['\"]")
_TITLE_LINK_RE = re.compile(r"<a\b([^>]*\bjs-o-link\b[^>]*)>(.*?)</a>", re.DOTALL)
_COMPANY_LINK_RE = re.compile(
    r"<a\b([^>]*\boffer-grid-article-company-url\b[^>]*)>(.*?)</a>", re.DOTALL
)
_PARAGRAPH_RE = re.compile(r"<p\b([^>]*)>(.*?)</p>", re.DOTALL)
_DIV_RE = re.compile(r"<div\b([^>]*)>", re.DOTALL)
_SPAN_RE = re.compile(r"<span\b([^>]*)>", re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_BREAK_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BLOCK_END_RE = re.compile(r"</(?:p|div|li|ul|ol|section|h[1-6])\s*>", re.IGNORECASE)
_CLASS_RE = re.compile(r"class=[\"']([^\"']*)[\"']")
_HREF_RE = re.compile(r"href=[\"']([^\"']*)[\"']")
_PARENTHESIS_RE = re.compile(r"\s*\([^)]*\)\s*$")

# -- The offer page ---------------------------------------------------------

_DETAIL_TITLE_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.DOTALL)
_DETAIL_HEADLINE_RE = re.compile(r'<p\b[^>]*class="fs16"[^>]*>(.*?)</p>', re.DOTALL)
_DETAIL_SECTION_RE = re.compile(r"<div\b[^>]*\bdiv-link=[\"']oferta[\"'][^>]*>", re.DOTALL)
_DETAIL_ATTRIBUTE_RE = re.compile(r"<span\b([^>]*)>(.*?)</span>", re.DOTALL)
_DETAIL_DESCRIPTION_RE = re.compile(r'<p\b[^>]*class="mbB"[^>]*>(.*?)</p>', re.DOTALL)
_DETAIL_LIST_RE = re.compile(r"<ul\b[^>]*>(.*?)</ul>", re.DOTALL)
_DETAIL_ITEM_RE = re.compile(r"<li\b[^>]*>(.*?)</li>", re.DOTALL)
_DETAIL_AGE_RE = re.compile(r'<p\b[^>]*class="fc_aux fs13"[^>]*>(.*?)</p>', re.DOTALL)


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


def _block_text(fragment: str | None) -> str | None:
    """Strip tags keeping the block structure as newlines (a description)."""
    if fragment is None:
        return None
    text = _BREAK_TAG_RE.sub("\n", fragment)
    text = _BLOCK_END_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = html_module.unescape(text)
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = "\n".join(line for line in lines if line)
    return text.strip() or None


def _classes(attributes: str) -> set[str]:
    """Return the class names of an element."""
    match = _CLASS_RE.search(attributes)
    if match is None:
        return set()
    return set(match.group(1).split())


def _inner_html(body: str, match: re.Match[str], tag: str) -> str:
    """Return the inner HTML of the element ``match`` opens.

    A depth scan is used instead of a non-greedy regex because the offer
    page nests the elements it wraps (the attributes, the apply button).
    """
    rest = body[match.end():]
    depth = 1
    for tag_match in re.finditer(rf"<(/?){tag}\b[^>]*>", rest, re.IGNORECASE):
        depth += -1 if tag_match.group(1) else 1
        if depth == 0:
            return rest[: tag_match.start()]
    return rest


def _fold(text: str) -> str:
    """Lowercase a text and drop its accents."""
    decomposed = unicodedata.normalize("NFD", text)
    folded = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return folded.lower()


def _slugify(value: str) -> str:
    """Turn a text into the slug the board uses for it.

    The text is lowercased, its accents are dropped (the board publishes
    "disenador", not "diseñador"), every run of non-alphanumeric
    characters becomes a dash and the dashes at the edges are removed.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", _fold(value or ""))
    return slug.strip("-")


def _absolute_url(href: str | None) -> str | None:
    """Return the absolute URL of a link of the board.

    The fragment of the list page (``#lc=ListOffers-...``) is a scroll
    anchor: it says nothing about the offer and is left out.
    """
    if not href:
        return None
    href = html_module.unescape(href.strip()).split("#")[0]
    if not href:
        return None
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return urllib.parse.urljoin(f"{_BASE_URL}/", href.lstrip("/"))


def _age_delta(age_text: str | None, now: datetime) -> datetime | None:
    """Return when a posting was published.

    The board writes "Hace 3 horas (actualizada)": the parenthetical is
    not part of the age, so it is removed before the shared parser sees
    the text. An age the parser does not understand stays unknown: an
    unknown date is never mistaken for a recent one.
    """
    if not age_text:
        return None
    cleaned = _PARENTHESIS_RE.sub("", age_text).strip()
    delta = parse_relative_age(cleaned)
    if delta is None:
        return None
    return now - delta


def _criteria_key(tag: str) -> str | None:
    """Return the name of the criterion an attribute of the offer names."""
    folded = _fold(tag)
    if tag.strip().startswith("$"):
        return "Salario"
    if "contrato" in folded:
        return "Tipo de contrato"
    if "tiempo completo" in folded or "medio tiempo" in folded or "por horas" in folded:
        return "Jornada"
    if "presencial" in folded or "remoto" in folded or "hibrid" in folded or "mixto" in folded:
        return "Modalidad"
    return None


class ComputrabajoSession:
    """One opener with one cookie jar, reused by every request.

    A fresh request per call makes every request look like a brand new
    client; keeping the cookie jar alive lets the session look like one
    browser.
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


class ComputrabajoJobProvider:
    """Searches the offers published by Computrabajo Colombia."""

    provider_name = "computrabajo"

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
    #: Twelve: the listing of the board is fast (twenty postings in
    #: 0.71 s) and it does not throttle, so the detail of the postings
    #: that look closest to the CV is worth a request. The listing
    #: publishes no description, so the detail is the only place where
    #: the requirements of an offer can be read.
    detail_fetch_budget: int = 12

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
        max_results: int = DEFAULT_MAX_RESULTS,
    ) -> None:
        #: The session used by the default transport; ``None`` when the
        #: caller injected its own ``fetch``.
        self.session: ComputrabajoSession | None = None
        if fetch is not None:
            self._fetch_impl = fetch
        else:
            self.session = ComputrabajoSession(timeout)
            self._fetch_impl = self.session.fetch
        self._now = now if now is not None else datetime.now
        self._sleep = sleep
        self._clock = clock
        self._retry_delays = tuple(retry_delays)
        self._budget_seconds = budget_seconds
        self._timeout = timeout
        self._max_results = max_results
        #: job id -> the URL of the offer, learned from the last search.
        self._detail_urls: dict[str, str] = {}

    # -- public API ---------------------------------------------------------

    def search(self, query: JobQuery) -> list[JobPosting]:
        """Return the offers the board publishes for the query.

        The board publishes the offers of the city, newest first; it has
        no pagination parameter and no freshness filter, so the window
        the user asked for is applied by the service.
        """
        body = self._request(self._search_url(query), deadline=self._deadline())
        now = self._now()

        postings: list[JobPosting] = []
        detail_urls: dict[str, str] = {}
        seen: set[str] = set()
        for card_match in _CARD_RE.finditer(body):
            posting = self._parse_card(card_match.group(1), card_match.group(2), now)
            if posting is None or posting.id in seen:
                continue
            seen.add(posting.id)
            postings.append(posting)
            if posting.url:
                detail_urls[posting.id] = posting.url
            if len(postings) >= self._max_results:
                break

        self._detail_urls = detail_urls
        return postings

    def get_detail(self, job_id: str) -> JobPosting | None:
        """Return the full offer, or ``None`` when it is not known.

        The URL of an offer carries the slug of the offer, which cannot
        be derived from the id. The provider therefore resolves the
        detail from the URL of the card it already has; an id it never
        saw is answered with ``None`` instead of a request to a URL
        that could only fail.
        """
        url = self._detail_urls.get(job_id)
        if url is None:
            return None
        body = self._request(url, deadline=self._deadline(), allow_404=True)
        if body is None:
            return None
        return self._parse_detail(job_id, body, url)

    # -- internals ----------------------------------------------------------

    def _search_url(self, query: JobQuery) -> str:
        role = _slugify(query.keywords)
        if query.location:
            return f"{_BASE_URL}/trabajo-de-{role}-en-{_slugify(query.location)}"
        return f"{_BASE_URL}/trabajo-de-{role}"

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
                    f"Computrabajo ran out of its time budget "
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
                                f"Computrabajo throttled the request (HTTP {exc.code}) and "
                                f"the time budget ({self._budget_seconds:.0f} s) does not "
                                "allow another attempt. Try another provider or back off."
                            ) from exc
                        self._sleep(delay)
                        continue
                    raise JobSearchThrottled(
                        f"Computrabajo throttled the request (HTTP {exc.code}). Try "
                        "another provider or back off before retrying."
                    ) from exc
                raise JobSearchError(
                    f"Computrabajo request failed with HTTP {exc.code}."
                ) from exc
            except urllib.error.URLError as exc:
                raise JobSearchError(f"Computrabajo request failed: {exc.reason}") from exc
        raise JobSearchError("Computrabajo request failed: no attempt was made.")

    def _parse_card(self, attributes: str, card: str, now: datetime) -> JobPosting | None:
        id_match = _DATA_ID_RE.search(attributes)
        if id_match is None:
            return None
        job_id = id_match.group(1)

        title_match = _TITLE_LINK_RE.search(card)
        title = _one_line(title_match.group(2)) if title_match is not None else None
        href = None
        if title_match is not None:
            href_match = _HREF_RE.search(title_match.group(1))
            href = href_match.group(1) if href_match is not None else None

        company = None
        company_match = _COMPANY_LINK_RE.search(card)
        if company_match is not None:
            company = _one_line(company_match.group(2))

        location = None
        age_text = None
        for paragraph_attributes, inner in _PARAGRAPH_RE.findall(card):
            classes = _classes(paragraph_attributes)
            text = _one_line(inner)
            if not text:
                continue
            if {"dFlex", "vm_fx"} <= classes:
                # The company is published as a link; when the company
                # hides itself the paragraph carries a plain text.
                if company is None:
                    company = text
            elif {"fs16", "fc_base", "mt5"} <= classes:
                if location is None:
                    location = text
            elif {"fs13", "fc_aux", "mt15"} <= classes:
                if age_text is None:
                    age_text = text

        modality, salary = self._parse_card_details(card)

        criteria: dict[str, str] = {}
        if modality:
            criteria["Modalidad"] = modality
        if salary:
            criteria["Salario"] = salary

        return JobPosting(
            id=job_id,
            title=title or "",
            company=company or "",
            location=location or "",
            url=_absolute_url(href) or "",
            source=self.provider_name,
            age_text=age_text,
            posted_at=_age_delta(age_text, now),
            criteria=criteria,
        )

    @staticmethod
    def _parse_card_details(card: str) -> tuple[str | None, str | None]:
        """Return the modality and the salary a card publishes.

        Both are items of the ``<div class="fs13 mt15">`` block: the
        modality is the one that carries the ``i_home_office`` icon, the
        salary the one that carries the ``i_salary`` icon.
        """
        scope = card
        for match in _DIV_RE.finditer(card):
            if {"fs13", "mt15"} <= _classes(match.group(1)):
                scope = _inner_html(card, match, "div")
                break

        modality: str | None = None
        salary: str | None = None
        for match in _SPAN_RE.finditer(scope):
            if not {"dIB", "mr10"} <= _classes(match.group(1)):
                continue
            inner = _inner_html(scope, match, "span")
            text = _one_line(inner)
            if "i_home_office" in inner:
                modality = text
            elif "i_salary" in inner:
                salary = text
        return modality, salary

    def _parse_detail(self, job_id: str, body: str, url: str) -> JobPosting | None:
        title_match = _DETAIL_TITLE_RE.search(body)
        title = _one_line(title_match.group(1)) if title_match is not None else None
        if not title:
            return None

        company = ""
        location = ""
        headline_match = _DETAIL_HEADLINE_RE.search(body)
        if headline_match is not None:
            headline = _one_line(headline_match.group(1)) or ""
            company, _, location = headline.rpartition(" - ")
            if not company:
                company = headline
                location = ""

        section_match = _DETAIL_SECTION_RE.search(body)
        section = (
            _inner_html(body, section_match, "div")
            if section_match is not None
            else body
        )

        criteria = self._parse_detail_criteria(section)
        description_match = _DETAIL_DESCRIPTION_RE.search(section)
        age_match = _DETAIL_AGE_RE.search(section)

        age_text = _one_line(age_match.group(1)) if age_match is not None else None

        return JobPosting(
            id=job_id,
            title=title,
            company=company,
            location=location,
            url=url,
            source=self.provider_name,
            age_text=age_text,
            posted_at=_age_delta(age_text, self._now()),
            description=_block_text(
                description_match.group(1) if description_match is not None else None
            ),
            criteria=criteria,
        )

    @staticmethod
    def _parse_detail_criteria(section: str) -> dict[str, str]:
        """Return the criteria the offer page publishes.

        The attributes of the offer are tags without a name: the salary,
        the contract, the working time and the modality are told apart by
        what they say. The requirements and the keywords of the offer are
        kept as they are.
        """
        criteria: dict[str, str] = {}
        others: list[str] = []

        for match in _DETAIL_ATTRIBUTE_RE.finditer(section):
            if not {"tag", "base"} <= _classes(match.group(1)):
                continue
            text = _one_line(match.group(2))
            if not text:
                continue
            key = _criteria_key(text)
            if key is None:
                others.append(text)
            else:
                criteria[key] = text

        if others:
            criteria["Atributos"] = " | ".join(others)

        requirements: list[str] = []
        list_match = _DETAIL_LIST_RE.search(section)
        if list_match is not None:
            for item_match in _DETAIL_ITEM_RE.finditer(list_match.group(1)):
                item = _one_line(item_match.group(1))
                if item:
                    requirements.append(item)
        if requirements:
            criteria["Requisitos"] = " | ".join(requirements)

        for _attributes, inner in _PARAGRAPH_RE.findall(section):
            text = _one_line(inner) or ""
            if not text.lower().startswith("palabras clave"):
                continue
            criteria["Palabras clave"] = text.split(":", 1)[-1].strip()
            break

        return criteria


__all__ = ["ComputrabajoJobProvider", "ComputrabajoSession"]
