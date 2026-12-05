"""
Tests for the LinkedIn guest job provider.

No network access: every test injects a ``fetch`` callable and a ``now``
clock, and parses the real captured markup under ``tests/fixtures``.
"""

from __future__ import annotations

import http.cookiejar
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, ".")

from adapters.jobs.linkedin_guest_provider import (
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_RETRY_DELAYS,
    DEFAULT_TIMEOUT_SECONDS,
    LinkedInGuestJobProvider,
    LinkedInSession,
)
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


class SequenceFetch:
    """Fetch stub that replays a list of bodies/errors, in order.

    The last response is repeated once the list is exhausted.
    """

    def __init__(self, *responses: str | Exception) -> None:
        self.responses = list(responses)
        self.urls: list[str] = []

    @property
    def calls(self) -> int:
        return len(self.urls)

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        response = self.responses[min(len(self.urls) - 1, len(self.responses) - 1)]
        if isinstance(response, Exception):
            raise response
        return response


class FakeClock:
    """Monotonic clock the test drives."""

    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def _throttled_fetch(clock: FakeClock, duration: float):
    """A fetch that answers 429 after ``duration`` seconds."""

    def fetch(url: str) -> str:
        clock.advance(duration)
        raise _http_error(429)

    return fetch


def _provider(fetch: RecordingFetch | SequenceFetch, **kwargs) -> LinkedInGuestJobProvider:
    """A provider that never waits: the retry delays are injected."""
    options: dict[str, object] = {
        "fetch": fetch,
        "now": lambda: NOW,
        "sleep": lambda _seconds: None,
        "retry_delays": (0.0,),
    }
    options.update(kwargs)
    return LinkedInGuestJobProvider(**options)  # type: ignore[arg-type]


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://www.linkedin.com/x", code=code, msg="err", hdrs=None, fp=None
    )


def _card(job_id: str, title: str = "Senior Python Developer") -> str:
    """One search card, with the exact date the board publishes."""
    return (
        f'<li><div data-entity-urn="urn:li:jobPosting:{job_id}">'
        f'<h3 class="base-search-card__title">{title}</h3>'
        f'<h4 class="base-search-card__subtitle">Acme</h4>'
        f'<span class="job-search-card__location">Cali</span>'
        f'<time class="job-search-card__listdate" datetime="2026-12-01">Hace 2 días</time>'
        f"</div></li>"
    )


def _page(job_ids: list[str]) -> str:
    return "<ul>" + "".join(_card(job_id) for job_id in job_ids) + "</ul>"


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


def test_search_keeps_the_relative_age_text_for_display() -> None:
    fetch = RecordingFetch(body=_fixture("linkedin_guest_search.html"))
    postings = _provider(fetch).search(JobQuery(keywords="dev"))

    assert postings[0].age_text == "Hace 2 días"
    assert postings[1].age_text == "Hace 2 semanas"


def test_search_prefers_the_exact_date_over_the_relative_text() -> None:
    """The board writes "Hace 2 días" for two days ago and for three;
    the ``datetime`` attribute carries the real day, so it wins."""
    fetch = RecordingFetch(body=_fixture("linkedin_guest_search.html"))
    postings = _provider(fetch).search(JobQuery(keywords="dev"))

    assert postings[0].age_text == "Hace 2 días"
    assert postings[0].posted_at == datetime(2026, 12, 1, 0, 0, 0)
    assert postings[1].posted_at == datetime(2026, 11, 17, 0, 0, 0)
    assert postings[2].posted_at == datetime(2026, 11, 29, 0, 0, 0)


def test_search_falls_back_to_the_relative_text_without_an_exact_date() -> None:
    body = (
        '<li><div data-entity-urn="urn:li:jobPosting:1">'
        '<h3 class="base-search-card__title">Dev</h3>'
        '<time class="job-search-card__listdate">Hace 4 horas</time>'
        "</div></li>"
    )
    posting = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="dev"))[0]

    assert posting.posted_at == datetime(2026, 12, 4, 8, 0, 0)


def test_an_unreadable_date_falls_back_to_the_relative_text() -> None:
    body = (
        '<li><div data-entity-urn="urn:li:jobPosting:1">'
        '<h3 class="base-search-card__title">Dev</h3>'
        '<time class="job-search-card__listdate" datetime="not-a-date">Hace 4 horas</time>'
        "</div></li>"
    )
    posting = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="dev"))[0]

    assert posting.posted_at == datetime(2026, 12, 4, 8, 0, 0)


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
    """Without an exact date the relative text is resolved against the
    injected clock, not against the real one."""
    body = (
        '<li><div data-entity-urn="urn:li:jobPosting:1">'
        '<h3 class="base-search-card__title">Dev</h3>'
        '<time class="job-search-card__listdate">Hace 2 días</time>'
        "</div></li>"
    )
    other_now = datetime(2026, 12, 10, 6, 0, 0)
    provider = LinkedInGuestJobProvider(fetch=RecordingFetch(body=body), now=lambda: other_now)
    postings = provider.search(JobQuery(keywords="dev"))

    assert postings[0].posted_at == datetime(2026, 12, 8, 6, 0, 0)


# ---------------------------------------------------------------------------
# search(): error mapping.
# ---------------------------------------------------------------------------


def test_search_raises_throttled_on_429() -> None:
    fetch = RecordingFetch(error=_http_error(429))
    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="dev"))
    # The request is retried once before the error travels: a throttled
    # board must be handed over to the next provider at once.
    assert len(fetch.urls) == 2


def test_search_raises_throttled_on_999() -> None:
    fetch = RecordingFetch(error=_http_error(999))
    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="dev"))


def test_search_raises_job_search_error_on_other_http_status() -> None:
    fetch = RecordingFetch(error=_http_error(500))
    with pytest.raises(JobSearchError) as excinfo:
        _provider(fetch).search(JobQuery(keywords="dev"))
    assert not isinstance(excinfo.value, JobSearchThrottled)
    # A server error is not a throttle: it is not worth retrying.
    assert len(fetch.urls) == 1


def test_search_raises_job_search_error_on_network_failure() -> None:
    fetch = RecordingFetch(error=urllib.error.URLError("sin red"))
    with pytest.raises(JobSearchError):
        _provider(fetch).search(JobQuery(keywords="dev"))


# ---------------------------------------------------------------------------
# Retry with backoff.
# ---------------------------------------------------------------------------


def test_search_retries_a_throttled_request_and_returns_the_results() -> None:
    fetch = SequenceFetch(
        _http_error(429),
        _fixture("linkedin_guest_search.html"),
    )
    postings = _provider(fetch).search(JobQuery(keywords="dev"))

    assert len(postings) == 3
    assert fetch.calls == 2


def test_search_waits_between_the_retries() -> None:
    delays: list[float] = []
    fetch = SequenceFetch(_http_error(429), _fixture("linkedin_guest_search.html"))
    provider = LinkedInGuestJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        sleep=delays.append,
        retry_delays=(1.0,),
    )

    provider.search(JobQuery(keywords="dev"))

    assert delays == [1.0]


def test_the_retries_use_the_injected_delays() -> None:
    delays: list[float] = []
    fetch = RecordingFetch(error=_http_error(429))
    provider = LinkedInGuestJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        sleep=delays.append,
        retry_delays=(1.0, 2.0),
        budget_seconds=60.0,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="dev"))

    assert delays == [1.0, 2.0]


def test_get_detail_retries_a_throttled_request() -> None:
    fetch = SequenceFetch(_http_error(429), _fixture("linkedin_guest_detail.html"))
    posting = _provider(fetch).get_detail("4482189009")

    assert posting is not None
    assert fetch.calls == 2


# ---------------------------------------------------------------------------
# The time budget.
# ---------------------------------------------------------------------------


def test_the_default_is_one_short_retry() -> None:
    """A 429 means "slow down": the request is retried once, with a
    short delay, and the error travels afterwards."""
    assert DEFAULT_RETRY_DELAYS == (2.0,)

    fetch = RecordingFetch(error=_http_error(429))
    provider = LinkedInGuestJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        sleep=lambda _seconds: None,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="dev"))

    assert len(fetch.urls) == 2


def test_the_documented_budget_leaves_room_for_the_whole_chain() -> None:
    """Two providers of the chain, 20 s each: the chain answers in 40 s,
    under the 60 s the front waits."""
    assert DEFAULT_TIMEOUT_SECONDS <= DEFAULT_BUDGET_SECONDS
    assert DEFAULT_BUDGET_SECONDS * 2 <= 60.0


def test_a_throttled_provider_gives_up_inside_its_budget() -> None:
    """The board answers 429 and the request burns the whole timeout:
    the provider gives up instead of retrying, because the budget does
    not allow another attempt."""
    clock = FakeClock()
    delays: list[float] = []
    provider = LinkedInGuestJobProvider(
        fetch=_throttled_fetch(clock, duration=DEFAULT_TIMEOUT_SECONDS),
        now=lambda: NOW,
        clock=clock,
        sleep=delays.append,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="dev"))

    assert delays == []
    assert clock.value <= DEFAULT_BUDGET_SECONDS


def test_the_worst_case_of_a_throttled_provider_is_inside_its_budget() -> None:
    """Even when the board answers fast, the provider never spends more
    than its budget: one retry plus one request."""
    clock = FakeClock()
    provider = LinkedInGuestJobProvider(
        fetch=_throttled_fetch(clock, duration=0.1),
        now=lambda: NOW,
        clock=clock,
        sleep=clock.advance,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="dev"))

    assert clock.value == pytest.approx(0.1 + DEFAULT_RETRY_DELAYS[0] + 0.1)
    assert clock.value <= DEFAULT_BUDGET_SECONDS


def test_the_page_walk_stops_when_the_budget_is_spent() -> None:
    """The pages already collected are the answer: a request that could
    take the whole timeout would blow the budget."""
    clock = FakeClock()
    requested: list[str] = []

    def fetch(url: str) -> str:
        requested.append(url)
        clock.advance(DEFAULT_TIMEOUT_SECONDS)
        return _page(["1", "2"])

    provider = LinkedInGuestJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        clock=clock,
        sleep=clock.advance,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
        page_size=2,
        max_pages=3,
    )

    postings = provider.search(JobQuery(keywords="dev"))

    assert len(requested) == 1
    assert len(postings) == 2
    assert clock.value <= DEFAULT_BUDGET_SECONDS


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


def test_get_detail_uses_the_exact_date_when_the_markup_has_one() -> None:
    body = (
        '<span class="posted-time-ago__text" datetime="2026-12-03">Hace 4 horas</span>'
        '<h2 class="top-card-layout__title">Dev</h2>'
    )
    posting = _provider(RecordingFetch(body=body)).get_detail("1")

    assert posting is not None
    assert posting.age_text == "Hace 4 horas"
    assert posting.posted_at == datetime(2026, 12, 3, 0, 0, 0)


# ---------------------------------------------------------------------------
# Pagination.
# ---------------------------------------------------------------------------


def test_search_walks_the_next_page_when_the_first_one_is_full() -> None:
    first = _page([str(index) for index in range(1, 11)])
    second = _page([str(index) for index in range(11, 16)])
    fetch = SequenceFetch(first, second)

    postings = _provider(fetch, page_size=10).search(JobQuery(keywords="dev"))

    assert len(postings) == 15
    assert fetch.calls == 2
    assert "start=0" in fetch.urls[0]
    assert "start=10" in fetch.urls[1]


def test_search_stops_on_a_short_page() -> None:
    fetch = SequenceFetch(_page(["1"]))

    postings = _provider(fetch, page_size=10).search(JobQuery(keywords="dev"))

    assert len(postings) == 1
    assert fetch.calls == 1


def test_search_stops_on_an_empty_page() -> None:
    fetch = SequenceFetch(_page([str(index) for index in range(1, 11)]), "")

    postings = _provider(fetch, page_size=10).search(JobQuery(keywords="dev"))

    assert len(postings) == 10
    assert fetch.calls == 2


def test_search_deduplicates_the_postings_across_pages() -> None:
    first = _page([str(index) for index in range(1, 11)])
    second = _page(["10", "11", "12"])
    fetch = SequenceFetch(first, second)

    postings = _provider(fetch, page_size=10).search(JobQuery(keywords="dev"))

    ids = [posting.id for posting in postings]
    assert len(ids) == len(set(ids))
    assert "11" in ids
    assert "10" in ids


def test_search_stops_when_a_page_repeats_the_previous_one() -> None:
    page = _page([str(index) for index in range(1, 11)])
    fetch = SequenceFetch(page, page)

    postings = _provider(fetch, page_size=10).search(JobQuery(keywords="dev"))

    assert len(postings) == 10
    assert fetch.calls == 2


def test_search_caps_the_total_number_of_results() -> None:
    first = _page([str(index) for index in range(1, 11)])
    second = _page([str(index) for index in range(11, 21)])
    fetch = SequenceFetch(first, second, second)

    postings = _provider(fetch, page_size=10, max_pages=3, max_results=12).search(
        JobQuery(keywords="dev")
    )

    assert len(postings) == 12
    assert fetch.calls == 2


def test_search_keeps_the_first_page_when_a_later_page_fails() -> None:
    first = _page([str(index) for index in range(1, 11)])
    fetch = SequenceFetch(first, _http_error(500))

    postings = _provider(fetch, page_size=10).search(JobQuery(keywords="dev"))

    assert len(postings) == 10


def test_search_fails_when_the_first_page_fails() -> None:
    fetch = SequenceFetch(_http_error(500))

    with pytest.raises(JobSearchError):
        _provider(fetch, page_size=10).search(JobQuery(keywords="dev"))


def test_search_starts_the_walk_at_the_requested_offset() -> None:
    fetch = SequenceFetch(_page(["1"]))

    _provider(fetch, page_size=10).search(JobQuery(keywords="dev", start=20))

    assert "start=20" in fetch.urls[0]


# ---------------------------------------------------------------------------
# Session reuse.
# ---------------------------------------------------------------------------


def test_the_session_carries_one_cookie_jar() -> None:
    session = LinkedInSession(timeout=1.0)

    processors = [
        handler
        for handler in session.opener.handlers
        if isinstance(handler, urllib.request.HTTPCookieProcessor)
    ]
    assert processors
    assert processors[0].cookiejar is session.cookie_jar
    assert isinstance(session.cookie_jar, http.cookiejar.CookieJar)


def test_the_provider_reuses_one_session_for_every_request() -> None:
    provider = LinkedInGuestJobProvider(now=lambda: NOW)

    assert provider.session is not None
    assert provider._fetch_impl.__self__ is provider.session


def test_an_injected_fetch_does_not_open_a_session() -> None:
    provider = _provider(RecordingFetch(body=""))

    assert provider.session is None


# ---------------------------------------------------------------------------
# The budget of details.
# ---------------------------------------------------------------------------


def test_the_provider_declares_no_detail_budget() -> None:
    """The guest endpoints throttle hard: after a thirty-posting search
    the board answers 429 on the *third* detail call. A detail of a
    whole list would cost the searches that come after it."""
    assert LinkedInGuestJobProvider.detail_fetch_budget == 0
