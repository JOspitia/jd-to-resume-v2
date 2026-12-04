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
search returned nothing.
"""

from __future__ import annotations

import html as html_module
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Callable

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
    """Drop the timezone so every provider's dates stay comparable."""
    return value.replace(tzinfo=None)


def _resolve_posted_at(age_text: str | None, date_attr: str | None, now: datetime) -> datetime | None:
    delta = parse_relative_age(age_text)
    if delta is not None:
        return now - delta
    if date_attr:
        try:
            parsed = datetime.fromisoformat(date_attr.replace("Z", "+00:00"))
        except ValueError:
            return None
        return _naive(parsed)
    return None


def _encode_params(params: list[tuple[str, str]]) -> str:
    """Percent-encode every value, spaces included (``%20``, not ``+``)."""
    return "&".join(
        f"{urllib.parse.quote(key, safe='')}={urllib.parse.quote(value, safe='')}"
        for key, value in params
    )


def _default_fetch(url: str, timeout: float) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept-Language": _ACCEPT_LANGUAGE}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


class LinkedInGuestJobProvider:
    """Searches LinkedIn postings through the public guest endpoints."""

    provider_name = "linkedin_guest"

    def __init__(
        self,
        fetch: Callable[[str], str] | None = None,
        now: Callable[[], datetime] | None = None,
        timeout: float = 20.0,
    ) -> None:
        self._fetch_impl = fetch if fetch is not None else (lambda url: _default_fetch(url, timeout))
        self._now = now if now is not None else datetime.now

    # -- public API ---------------------------------------------------------

    def search(self, query: JobQuery) -> list[JobPosting]:
        params: list[tuple[str, str]] = [("keywords", query.keywords)]
        if query.location:
            params.append(("location", query.location))
        params.append(("start", str(query.start)))
        if query.freshness_seconds:
            params.append(("f_TPR", f"r{query.freshness_seconds}"))

        body = self._request(f"{_SEARCH_URL}?{_encode_params(params)}")
        now = self._now()

        postings: list[JobPosting] = []
        for card in _CARD_RE.findall(body):
            posting = self._parse_card(card, now)
            if posting is not None:
                postings.append(posting)
        return postings

    def get_detail(self, job_id: str) -> JobPosting | None:
        body = self._request(f"{_DETAIL_URL}/{urllib.parse.quote(job_id, safe='')}", allow_404=True)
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
            posted_at=_resolve_posted_at(age_text, None, self._now()),
            description=_block_text(_element_inner(body, _DESCRIPTION_OPEN_RE)),
            criteria=self._parse_criteria(body),
            applicants_text=_one_line(_first(_DETAIL_APPLICANTS_RE, body)),
        )

    # -- internals ----------------------------------------------------------

    def _request(self, url: str, *, allow_404: bool = False) -> str | None:
        try:
            return self._fetch_impl(url)
        except urllib.error.HTTPError as exc:
            if allow_404 and exc.code == 404:
                return None
            if exc.code in _THROTTLED_STATUS_CODES:
                raise JobSearchThrottled(
                    f"LinkedIn throttled the request (HTTP {exc.code}). "
                    "Serve a cached result or back off before retrying."
                ) from exc
            raise JobSearchError(f"LinkedIn request failed with HTTP {exc.code}.") from exc
        except urllib.error.URLError as exc:
            raise JobSearchError(f"LinkedIn request failed: {exc.reason}") from exc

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


__all__ = ["LinkedInGuestJobProvider"]
