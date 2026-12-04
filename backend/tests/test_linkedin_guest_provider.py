"""
Tests for the LinkedIn guest job provider.

No network access: every test injects a ``fetch`` callable and a ``now``
clock, and parses the real captured markup under ``tests/fixtures``.
"""

from __future__ import annotations

import sys
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, ".")

from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider
from domain.job_posting import JobQuery, JobSearchError, JobSearchThrottled

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 4, 12, 0, 0)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class RecordingFetch:
    """Fetch stub that records URLs and replays canned bodies/errors."""

    def __init__(self, body: str = "", error: Exception | None = None) -> None:
        self.body = body
        self.error = error
        self.urls: list[str] = []

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        if self.error is not None:
            raise self.error
        return self.body


def _provider(fetch: RecordingFetch) -> LinkedInGuestJobProvider:
    return LinkedInGuestJobProvider(fetch=fetch, now=lambda: NOW)


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://www.linkedin.com/x", code=code, msg="err", hdrs=None, fp=None
    )


# ---------------------------------------------------------------------------
# search(): URL construction.
# ---------------------------------------------------------------------------


def test_search_builds_url_with_keywords_location_and_start() -> None:
    fetch = RecordingFetch(body="")
    _provider(fetch).search(
        JobQuery(keywords="desarrollador de software", location="Cali, Valle del Cauca", start=20)
    )
    assert fetch.urls == [
        "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
        "?keywords=desarrollador%20de%20software"
        "&location=Cali%2C%20Valle%20del%20Cauca"
        "&start=20"
    ]


def test_search_omits_location_when_not_given() -> None:
    fetch = RecordingFetch(body="")
    _provider(fetch).search(JobQuery(keywords="dev"))
    assert "location=" not in fetch.urls[0]
    assert fetch.urls[0].endswith("?keywords=dev&start=0")


def test_search_adds_freshness_filter() -> None:
    fetch = RecordingFetch(body="")
    _provider(fetch).search(JobQuery(keywords="dev", freshness_seconds=3600))
    assert fetch.urls[0].endswith("&start=0&f_TPR=r3600")


def test_search_escapes_special_characters_in_query() -> None:
    fetch = RecordingFetch(body="")
    _provider(fetch).search(JobQuery(keywords="C++ & React", location="Bogotá D.C."))
    url = fetch.urls[0]
    assert "keywords=C%2B%2B%20%26%20React" in url
    assert "location=Bogot%C3%A1%20D.C." in url
    assert " " not in url


# ---------------------------------------------------------------------------
# search(): parsing.
# ---------------------------------------------------------------------------


def test_search_parses_every_card_of_the_fixture() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_search.html"))
    postings = _provider(fetch).search(JobQuery(keywords="desarrollador de software"))

    assert [p.id for p in postings] == ["4496674029", "4491711432", "4496098260"]
    assert postings[0].title == "Full-Stack Developer (Django + React) - Remote Work"
    assert postings[0].company == "BairesDev"
    assert postings[0].location == "Valle del Cauca, Colombia"
    assert postings[1].location == "Cali, Valle del Cauca, Colombia"
    assert postings[2].company == "Bluelight"
    assert all(p.source == "linkedin_guest" for p in postings)


def test_search_keeps_relative_age_text_and_derives_posted_at() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_search.html"))
    postings = _provider(fetch).search(JobQuery(keywords="dev"))

    assert postings[0].age_text == "Hace 2 días"
    assert postings[0].posted_at == datetime(2026, 12, 2, 12, 0, 0)
    assert postings[1].age_text == "Hace 2 semanas"
    assert postings[1].posted_at == datetime(2026, 11, 20, 12, 0, 0)
    assert postings[2].posted_at == datetime(2026, 11, 30, 12, 0, 0)


def test_search_url_is_absolute_and_unescaped() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_search.html"))
    posting = _provider(fetch).search(JobQuery(keywords="dev"))[0]

    assert posting.url.startswith("https://co.linkedin.com/jobs/view/")
    assert "&amp;" not in posting.url
    assert "4496674029" in posting.url


def test_search_returns_empty_list_when_no_cards() -> None:
    fetch = RecordingFetch(body="<ul></ul>")
    assert _provider(fetch).search(JobQuery(keywords="dev")) == []


def test_search_skips_cards_without_job_id() -> None:
    body = "<li><h3 class=\"base-search-card__title\">Sin id</h3></li>"
    fetch = RecordingFetch(body=body)
    assert _provider(fetch).search(JobQuery(keywords="dev")) == []


def test_search_falls_back_to_date_attribute_when_age_text_unknown() -> None:
    body = (
        '<li><div data-entity-urn="urn:li:jobPosting:1">'
        '<h3 class="base-search-card__title">Dev</h3>'
        '<h4 class="base-search-card__subtitle">Acme</h4>'
        '<span class="job-search-card__location">Cali</span>'
        '<time class="job-search-card__listdate" datetime="2026-12-01">Recién publicado</time>'
        "</div></li>"
    )
    posting = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="dev"))[0]

    assert posting.age_text == "Recién publicado"
    assert posting.posted_at == datetime(2026, 12, 1, 0, 0, 0)


def test_search_leaves_posted_at_none_without_any_date() -> None:
    body = (
        '<li><div data-entity-urn="urn:li:jobPosting:1">'
        '<h3 class="base-search-card__title">Dev</h3>'
        '<h4 class="base-search-card__subtitle">Acme</h4>'
        '<span class="job-search-card__location">Cali</span>'
        "</div></li>"
    )
    posting = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="dev"))[0]

    assert posting.posted_at is None
    assert posting.age_text is None


def test_search_uses_the_injected_clock() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_search.html"))
    other_now = datetime(2026, 12, 10, 6, 0, 0)
    provider = LinkedInGuestJobProvider(fetch=fetch, now=lambda: other_now)
    postings = provider.search(JobQuery(keywords="dev"))

    assert postings[0].posted_at == datetime(2026, 12, 8, 6, 0, 0)


# ---------------------------------------------------------------------------
# search(): error mapping.
# ---------------------------------------------------------------------------


def test_search_raises_throttled_on_429() -> None:
    fetch = RecordingFetch(error=_http_error(429))
    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="dev"))


def test_search_raises_throttled_on_999() -> None:
    fetch = RecordingFetch(error=_http_error(999))
    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="dev"))


def test_search_raises_job_search_error_on_other_http_status() -> None:
    fetch = RecordingFetch(error=_http_error(500))
    with pytest.raises(JobSearchError) as excinfo:
        _provider(fetch).search(JobQuery(keywords="dev"))
    assert not isinstance(excinfo.value, JobSearchThrottled)


def test_search_raises_job_search_error_on_network_failure() -> None:
    fetch = RecordingFetch(error=urllib.error.URLError("sin red"))
    with pytest.raises(JobSearchError):
        _provider(fetch).search(JobQuery(keywords="dev"))


# ---------------------------------------------------------------------------
# get_detail().
# ---------------------------------------------------------------------------


def test_get_detail_url() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_detail.html"))
    _provider(fetch).get_detail("4482189009")
    assert fetch.urls == [
        "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/4482189009"
    ]


def test_get_detail_parses_topcard_fields() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_detail.html"))
    posting = _provider(fetch).get_detail("4482189009")

    assert posting is not None
    assert posting.id == "4482189009"
    assert posting.title == "Forward Deployed Engineer (TypeScript + AI) - Remote - Colombia"
    assert posting.company == "FullStack"
    assert posting.location == "Palmira, Valle del Cauca, Colombia"
    assert posting.age_text == "Hace 4 horas"
    assert posting.posted_at == datetime(2026, 12, 4, 8, 0, 0)
    assert posting.source == "linkedin_guest"


def test_get_detail_parses_description_as_plain_text() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_detail.html"))
    posting = _provider(fetch).get_detail("4482189009")

    assert posting is not None
    assert posting.description is not None
    assert "About FullStack" in posting.description
    assert "<" not in posting.description
    assert "&amp;" not in posting.description
    assert "\n" in posting.description


def test_get_detail_parses_criteria_pairs() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_detail.html"))
    posting = _provider(fetch).get_detail("4482189009")

    assert posting is not None
    assert posting.criteria == {
        "Nivel de antigüedad": "Intermedio",
        "Tipo de empleo": "Jornada completa",
        "Sectores": (
            "Servicios y consultoría de TI, Seguridad de redes y sistemas "
            "informáticos y Servicios de información"
        ),
    }


def test_get_detail_parses_applicants_text() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_detail.html"))
    posting = _provider(fetch).get_detail("4482189009")

    assert posting is not None
    assert posting.applicants_text == "Sé de los primeros 25 solicitantes"


def test_get_detail_returns_none_on_404() -> None:
    fetch = RecordingFetch(error=_http_error(404))
    assert _provider(fetch).get_detail("1") is None


def test_get_detail_raises_throttled_on_429() -> None:
    fetch = RecordingFetch(error=_http_error(429))
    with pytest.raises(JobSearchThrottled):
        _provider(fetch).get_detail("1")


def test_get_detail_returns_none_when_body_has_no_title() -> None:
    fetch = RecordingFetch(body="<div>nada</div>")
    assert _provider(fetch).get_detail("1") is None
