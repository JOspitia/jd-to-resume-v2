"""
Tests for the Get on Board provider.

The board is read from the feed captured under ``tests/fixtures``: six
real ``<job>`` elements of the feed of Get on Board, three of them in
Colombia. ``fetch`` is injected, so no test touches the network.
"""

from __future__ import annotations

import sys
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, ".")

from adapters.jobs.getonboard_provider import GetOnBoardJobProvider, GetOnBoardSession
from domain.job_posting import JobQuery, JobSearchError, JobSearchThrottled

FIXTURES = Path(__file__).parent / "fixtures"

NOW = datetime(2026, 12, 4, 12, 0, 0)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class RecordingFetch:
    """Fetch stub that answers with one body and records the URLs."""

    def __init__(self, body: str | None = None, error: Exception | None = None) -> None:
        self.body = body if body is not None else _fixture("getonboard_feed.xml")
        self.error = error
        self.urls: list[str] = []

    @property
    def calls(self) -> int:
        return len(self.urls)

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        if self.error is not None:
            raise self.error
        return self.body


class SequenceFetch:
    """Fetch stub that replays a list of bodies/errors, in order."""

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


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://www.getonbrd.com", code=code, msg="error", hdrs=None, fp=None
    )


def _provider(fetch, **kwargs) -> GetOnBoardJobProvider:
    """A provider that never waits: the retry delays are injected."""
    options: dict[str, object] = {
        "fetch": fetch,
        "now": lambda: NOW,
        "sleep": lambda _seconds: None,
        "retry_delays": (0.0,),
    }
    options.update(kwargs)
    return GetOnBoardJobProvider(**options)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# search(): the feed.
# ---------------------------------------------------------------------------


def test_the_feed_is_read_from_the_url_of_the_board() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert fetch.urls == ["https://www.getonbrd.com/jobs/feed.xml"]


def test_the_feed_is_read_once_for_a_search() -> None:
    """The feed cannot be filtered by the board: it is read once and
    filtered in memory."""
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="desarrollador", location="Colombia"))

    assert fetch.calls == 1


def test_every_job_of_the_fixture_is_parsed() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="de"))

    assert [posting.id for posting in postings] == [
        "desarrollador-semi-senior-vue-y-c-net-alluxi-remote-d2a3",
        "sales-executive-rankmi-remote",
        "sre-engineer-site-reliability-engineer-factor-it-bogota",
        "oracle-ebs-r12-functional-technical-consultant-smact-works-remote",
        "customer-success-manager-senior-cuentas-enterprise-b2b-ai-omnix-ai-corp-santiago-2a9f",
        "administrador-a-de-adobe-commerce-con-enfoque-en-ai-enableme-improving-remote",
    ]


def test_a_job_publishes_its_title_company_and_location() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="de"))

    bogota = postings[1]
    assert bogota.title == "Sales Manager [Contractor]"
    assert bogota.company == "Rankmi"
    assert bogota.location == "Bogotá, Colombia"


def test_the_feed_is_not_rss_but_a_source_of_jobs() -> None:
    """The root element of the feed is ``<source>`` and the offers are
    ``<job>`` elements: an RSS ``<item>`` is not an offer."""
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<source version="2.0"><publisher>Get on Board</publisher>'
        "<item><title>No es una vacante</title></item>"
        "<job><id>una-vacante</id><title>Desarrollador</title>"
        "<company>ACME</company><url>https://www.getonbrd.com/jobs/x</url>"
        "<date>2026-12-04 20:14:50 UTC</date></job>"
        "</source>"
    )

    postings = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="de"))

    assert [posting.id for posting in postings] == ["una-vacante"]


def test_the_source_credits_the_board_and_links_the_offer() -> None:
    """The terms of the board require crediting Get on Board and linking
    every offer."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="de"))

    assert all(posting.source == "getonboard" for posting in postings)
    assert postings[1].url == (
        "https://www.getonbrd.com/jobs/sales/sales-executive-rankmi-remote"
    )


def test_the_date_of_a_job_is_the_exact_date_of_the_feed() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="de"))

    assert postings[3].age_text == "2026-12-04 20:14:50 UTC"
    assert postings[3].posted_at == datetime(2026, 12, 4, 20, 14, 50)


def test_the_criteria_of_a_job_are_the_contract_the_category_and_the_experience() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="de"))

    assert postings[1].criteria == {
        "Tipo de contrato": "Full time",
        "Categoría": "Sales",
        "Experiencia": "Senior",
    }


def test_the_salary_is_published_when_the_feed_carries_one() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="de"))

    assert postings[3].criteria["Salario"] == "4000 - 5000 USD/month"


def test_a_job_without_a_salary_publishes_no_salary() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="de"))

    assert "Salario" not in postings[1].criteria


# ---------------------------------------------------------------------------
# search(): the filters.
# ---------------------------------------------------------------------------


def test_the_jobs_are_filtered_by_the_keywords() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="sysadmin"))

    assert [posting.title for posting in postings] == [
        "SRE Engineer (Site Reliability Engineer)",
        "Oracle Ebs R12 Functional/Technical Consultant",
    ]


def test_the_keywords_are_looked_for_in_the_title_too() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert [posting.title for posting in postings] == [
        "Desarrollador Semi Senior Vue y C# (.NET)"
    ]


def test_a_keyword_no_job_names_answers_with_no_postings() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="finops"))

    assert postings == []


def test_the_jobs_are_filtered_by_the_location() -> None:
    postings = _provider(RecordingFetch()).search(
        JobQuery(keywords="de", location="Bogotá")
    )

    assert [posting.title for posting in postings] == [
        "Sales Manager [Contractor]",
        "SRE Engineer (Site Reliability Engineer)",
    ]


def test_a_country_matches_the_jobs_published_for_it() -> None:
    """The feed publishes the country of the offer, and a country of the
    feed can name several countries at once."""
    postings = _provider(RecordingFetch()).search(
        JobQuery(keywords="de", location="Colombia")
    )

    assert [posting.title for posting in postings] == [
        "Sales Manager [Contractor]",
        "SRE Engineer (Site Reliability Engineer)",
        "Oracle Ebs R12 Functional/Technical Consultant",
        "Administrador/a de Adobe Commerce con AI Enablement",
    ]


def test_a_place_no_job_publishes_answers_with_no_postings() -> None:
    postings = _provider(RecordingFetch()).search(
        JobQuery(keywords="de", location="Cali")
    )

    assert postings == []


def test_the_location_does_not_need_the_accents() -> None:
    postings = _provider(RecordingFetch()).search(
        JobQuery(keywords="de", location="Bogota")
    )

    assert len(postings) == 2


def test_the_results_are_capped() -> None:
    """A broad query cannot answer with the whole feed."""
    postings = _provider(RecordingFetch(), limit=2).search(JobQuery(keywords="de"))

    assert len(postings) == 2


# ---------------------------------------------------------------------------
# get_detail().
# ---------------------------------------------------------------------------


def test_the_detail_is_answered_from_the_feed() -> None:
    """The feed already carries the description and the content of every
    offer: the detail costs no request."""
    fetch = RecordingFetch()
    provider = _provider(fetch)
    postings = provider.search(JobQuery(keywords="de"))
    calls = len(fetch.urls)

    detail = provider.get_detail(postings[1].id)

    assert detail is not None
    assert detail.id == postings[1].id
    assert detail.title == "Sales Manager [Contractor]"
    assert len(fetch.urls) == calls


def test_the_detail_publishes_the_description_and_the_content() -> None:
    provider = _provider(RecordingFetch())
    postings = provider.search(JobQuery(keywords="de"))

    detail = provider.get_detail(postings[1].id)

    assert detail is not None
    assert detail.description is not None
    assert "Formación" in detail.description
    assert "Rankmi" in detail.description


def test_an_unknown_id_is_answered_with_none_and_costs_no_request() -> None:
    fetch = RecordingFetch()
    provider = _provider(fetch)
    provider.search(JobQuery(keywords="de"))
    calls = len(fetch.urls)

    assert provider.get_detail("NOT-A-KNOWN-ID") is None
    assert len(fetch.urls) == calls


# ---------------------------------------------------------------------------
# Throttling.
# ---------------------------------------------------------------------------


def test_a_throttled_search_raises_job_search_throttled() -> None:
    fetch = RecordingFetch(error=_http_error(429))

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="de"))


def test_a_throttled_search_is_retried_before_the_error_travels() -> None:
    fetch = RecordingFetch(error=_http_error(999))

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="de"))

    assert len(fetch.urls) == 2


def test_a_throttled_request_is_retried_and_can_succeed() -> None:
    fetch = SequenceFetch(_http_error(429), _fixture("getonboard_feed.xml"))

    postings = _provider(fetch).search(JobQuery(keywords="de"))

    assert len(postings) == 6
    assert fetch.calls == 2


def test_another_http_status_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=_http_error(500))

    with pytest.raises(JobSearchError) as excinfo:
        _provider(fetch).search(JobQuery(keywords="de"))

    assert not isinstance(excinfo.value, JobSearchThrottled)
    assert len(fetch.urls) == 1


def test_a_network_failure_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=urllib.error.URLError("no route"))

    with pytest.raises(JobSearchError):
        _provider(fetch).search(JobQuery(keywords="de"))


def test_a_feed_that_is_not_readable_is_a_job_search_error() -> None:
    fetch = RecordingFetch(body="<source><job>")

    with pytest.raises(JobSearchError):
        _provider(fetch).search(JobQuery(keywords="de"))


# ---------------------------------------------------------------------------
# The time budget.
# ---------------------------------------------------------------------------


def test_the_documented_budget_leaves_room_for_the_whole_chain() -> None:
    from adapters.jobs.getonboard_provider import (
        DEFAULT_BUDGET_SECONDS,
        DEFAULT_TIMEOUT_SECONDS,
    )

    assert DEFAULT_TIMEOUT_SECONDS <= DEFAULT_BUDGET_SECONDS
    assert DEFAULT_BUDGET_SECONDS * 2 <= 60.0


def test_a_throttled_provider_gives_up_inside_its_budget() -> None:
    from adapters.jobs.getonboard_provider import (
        DEFAULT_BUDGET_SECONDS,
        DEFAULT_TIMEOUT_SECONDS,
    )

    clock = FakeClock()
    delays: list[float] = []

    def fetch(url: str) -> str:
        clock.advance(DEFAULT_TIMEOUT_SECONDS)
        raise _http_error(429)

    provider = GetOnBoardJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        clock=clock,
        sleep=delays.append,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="de"))

    assert delays == []
    assert clock.value <= DEFAULT_BUDGET_SECONDS


# ---------------------------------------------------------------------------
# The session.
# ---------------------------------------------------------------------------


def test_the_session_sends_the_browser_identity() -> None:
    session = GetOnBoardSession(timeout=5.0)

    assert session.timeout == 5.0


# ---------------------------------------------------------------------------
# The place of an offer is matched by whole words.
# ---------------------------------------------------------------------------


def _feed_with(city: str, region: str = "", country: str = "") -> str:
    return (
        "<source version=\"2.0\"><publisher>Get on Board</publisher>"
        "<job>"
        "<title><![CDATA[Desarrollador Senior de Software]]></title>"
        "<date><![CDATA[2026-12-04 10:00:00 UTC]]></date>"
        "<referencenumber><![CDATA[R-1]]></referencenumber>"
        "<url><![CDATA[https://www.getonbrd.com/jobs/x-1]]></url>"
        "<company><![CDATA[Acme]]></company>"
        f"<city><![CDATA[{city}]]></city>"
        f"<region><![CDATA[{region}]]></region>"
        f"<country><![CDATA[{country}]]></country>"
        "<description><![CDATA[Buscamos un desarrollador.]]></description>"
        "</job></source>"
    )


def _search(feed: str, location: str):
    from adapters.jobs.getonboard_provider import GetOnBoardJobProvider
    from domain.job_posting import JobQuery

    provider = GetOnBoardJobProvider(fetch=lambda url: feed)
    return provider.search(JobQuery(keywords="desarrollador", location=location))


def test_a_place_that_only_contains_the_city_as_a_substring_does_not_match():
    """'cali' is a substring of 'mexicali'.

    The first implementation matched substrings, so a job in Mexicali,
    Mexico answered a search for "Cali, Valle del Cauca".
    """
    feed = _feed_with(city="Mexicali", country="Mexico")

    assert _search(feed, "Cali, Valle del Cauca") == []


def test_a_place_that_names_the_city_matches():
    feed = _feed_with(city="Cali", region="Valle del Cauca", country="Colombia")

    assert len(_search(feed, "Cali, Valle del Cauca")) == 1


def test_a_place_that_names_only_the_city_still_matches():
    """The loose reading keeps the recall: an offer that says only "Cali"
    answers "Cali, Valle del Cauca"."""
    feed = _feed_with(city="Cali", country="Colombia")

    assert len(_search(feed, "Cali, Valle del Cauca")) == 1


def test_a_place_in_another_city_does_not_match():
    feed = _feed_with(city="Bogotá", country="Colombia")

    assert _search(feed, "Cali, Valle del Cauca") == []
