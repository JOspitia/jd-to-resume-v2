"""
Tests for the SerpApi provider (the "Google Jobs API").

There is no official Google Jobs API: the reachable one is SerpApi's
``google_jobs`` engine. The answer is read from the fixture captured
under ``tests/fixtures``, with the shape of a real answer of that engine.
``fetch`` is injected, so no test touches the network and no test spends
a credit of the quota.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, ".")

from adapters.jobs.serpapi_provider import SerpApiJobProvider, SerpApiSession
from domain.job_posting import JobQuery, JobSearchError, JobSearchThrottled

FIXTURES = Path(__file__).parent / "fixtures"

NOW = datetime(2026, 12, 4, 12, 0, 0)
API_KEY = "test-key"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _params(url: str) -> dict[str, str]:
    """Return the parameters of a URL, decoded."""
    return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))


class RecordingFetch:
    """Fetch stub that answers with one body and records the URLs."""

    def __init__(self, body: str | None = None, error: Exception | None = None) -> None:
        self.body = body if body is not None else _fixture("serpapi_google_jobs.json")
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
        url="https://serpapi.com", code=code, msg="error", hdrs=None, fp=None
    )


def _provider(fetch, **kwargs) -> SerpApiJobProvider:
    """A provider that never waits: the clock and the delays are injected."""
    options: dict[str, object] = {
        "api_key": API_KEY,
        "fetch": fetch,
        "now": lambda: NOW,
        "sleep": lambda _seconds: None,
    }
    options.update(kwargs)
    return SerpApiJobProvider(**options)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The API key.
# ---------------------------------------------------------------------------


def test_a_provider_without_a_key_cannot_be_built(monkeypatch) -> None:
    """SerpApi answers 401 without a key, so the provider refuses to be
    built without one: the factory decides whether it is built at all."""
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    with pytest.raises(ValueError):
        SerpApiJobProvider()


def test_an_empty_key_is_refused_as_well(monkeypatch) -> None:
    monkeypatch.setenv("SERPAPI_API_KEY", "   ")

    with pytest.raises(ValueError):
        SerpApiJobProvider()


def test_the_key_is_taken_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("SERPAPI_API_KEY", "key-from-the-environment")
    fetch = RecordingFetch()

    _provider(fetch, api_key=None).search(JobQuery(keywords="desarrollador"))

    assert _params(fetch.urls[0])["api_key"] == "key-from-the-environment"


# ---------------------------------------------------------------------------
# search(): the URL.
# ---------------------------------------------------------------------------


def test_the_search_asks_for_the_google_jobs_engine() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador de software"))

    assert fetch.urls[0].startswith("https://serpapi.com/search?")
    params = _params(fetch.urls[0])
    assert params["engine"] == "google_jobs"
    assert params["q"] == "desarrollador de software"
    assert params["api_key"] == API_KEY


def test_the_location_of_the_query_is_sent_to_the_engine() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(
        JobQuery(keywords="desarrollador", location="Cali, Valle del Cauca")
    )

    assert _params(fetch.urls[0])["location"] == "Cali, Valle del Cauca"


def test_a_query_without_a_location_sends_no_location() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert "location" not in _params(fetch.urls[0])


def test_the_offset_of_the_query_is_the_start_of_the_search() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador", start=20))

    assert _params(fetch.urls[0])["start"] == "20"


# ---------------------------------------------------------------------------
# search(): the normalization.
# ---------------------------------------------------------------------------


def test_every_job_of_the_fixture_is_parsed() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert [posting.title for posting in postings] == [
        "Desarrollador Backend Java",
        "Ingeniero de Software Full Stack",
        "Desarrollador de Software Junior",
    ]


def test_a_job_publishes_its_title_company_and_location() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].company == "Nube Fintech"
    assert postings[0].location == "Cali, Valle del Cauca, Colombia"


def test_the_source_is_the_aggregator_and_the_link_is_the_original_posting() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert all(posting.source == "serpapi" for posting in postings)
    assert postings[0].url == (
        "https://co.computrabajo.com/ofertas-de-trabajo/"
        "oferta-de-trabajo-de-desarrollador-backend-java-en-cali-12345678"
    )


def test_the_id_of_a_job_is_the_one_of_the_engine() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].id == "CgtmaXplcnMtcGxldmVpZWRlci1iYWNrZW5kLWphdmEtY2FsaS0xMjM0NTY3OA"


# ---------------------------------------------------------------------------
# search(): the age.
# ---------------------------------------------------------------------------


def test_the_relative_age_is_published_as_it_is() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].age_text == "2 days ago"


def test_the_date_is_derived_from_the_relative_age() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].posted_at == NOW - timedelta(days=2)
    assert postings[1].posted_at == NOW - timedelta(hours=5)


def test_the_age_falls_back_to_the_detected_extension() -> None:
    """A result without a top-level ``posted_at`` still knows how old it
    is: the engine publishes it as a detected extension."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[2].age_text == "3 weeks ago"
    assert postings[2].posted_at == NOW - timedelta(weeks=3)


def test_an_age_the_parser_does_not_understand_stays_unknown() -> None:
    """An unknown date is never mistaken for a recent one."""
    body = json.dumps(
        {
            "job_results": [
                {
                    "title": "Vacante sin fecha",
                    "company_name": "Nube Fintech",
                    "location": "Cali",
                    "apply_link": "https://example.org/oferta",
                    "posted_at": "hace un rato",
                    "job_id": "x-1",
                }
            ]
        }
    )

    postings = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="desarrollador"))

    assert postings[0].posted_at is None
    assert postings[0].age_text == "hace un rato"


def test_the_absolute_date_is_used_when_there_is_no_relative_age() -> None:
    body = json.dumps(
        {
            "job_results": [
                {
                    "title": "Vacante con fecha",
                    "company_name": "Nube Fintech",
                    "location": "Cali",
                    "apply_link": "https://example.org/oferta",
                    "date_posted": "2026-12-02",
                    "job_id": "x-1",
                }
            ]
        }
    )

    postings = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="desarrollador"))

    assert postings[0].age_text == "2026-12-02"
    assert postings[0].posted_at == datetime(2026, 12, 2)


# ---------------------------------------------------------------------------
# search(): the criteria and the description.
# ---------------------------------------------------------------------------


def test_the_salary_is_published_as_a_criterion() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].criteria["Salario"] == "$ 3.000.000 a $ 4.000.000"


def test_a_job_without_a_salary_publishes_no_salary() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert "Salario" not in postings[1].criteria


def test_the_work_from_home_extension_is_published_as_the_modality() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[1].criteria["Modalidad"] == "Remoto"
    assert "Modalidad" not in postings[0].criteria


def test_the_html_of_the_description_is_turned_into_readable_text() -> None:
    provider = _provider(RecordingFetch())
    postings = provider.search(JobQuery(keywords="desarrollador"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    description = detail.description
    assert description is not None
    assert "<b>" not in description
    assert "Buscamos un desarrollador backend" in description
    assert "Java 17 y Spring Boot" in description


def test_the_listing_does_not_carry_the_whole_description() -> None:
    """The description is kept for the detail: the listing stays light."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert all(posting.description is None for posting in postings)


# ---------------------------------------------------------------------------
# search(): the pagination.
# ---------------------------------------------------------------------------


def test_the_next_page_is_asked_for_with_the_token_of_the_answer() -> None:
    """The engine paginates with ``next_page_token``: the second request
    carries the token of the first answer."""
    fetch = SequenceFetch(
        _fixture("serpapi_google_jobs.json"),
        json.dumps({"job_results": []}),
    )

    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert fetch.calls == 2
    assert _params(fetch.urls[1])["next_page_token"] == "CgtmaXplcnMtbmV4dC1wYWdlLXRva2Vu"


def test_the_token_of_the_pagination_block_is_also_accepted() -> None:
    """SerpApi publishes the token inside ``serpapi_pagination``."""
    body = json.dumps(
        {
            "job_results": [],
            "serpapi_pagination": {"next_page_token": "token-de-la-bloque"},
        }
    )
    fetch = SequenceFetch(body, json.dumps({"job_results": []}))

    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert _params(fetch.urls[1])["next_page_token"] == "token-de-la-bloque"


def test_an_answer_without_a_token_ends_the_search() -> None:
    fetch = SequenceFetch(json.dumps({"job_results": []}))

    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert fetch.calls == 1


def test_the_number_of_pages_is_bounded() -> None:
    fetch = SequenceFetch(
        _fixture("serpapi_google_jobs.json"),
        _fixture("serpapi_google_jobs.json"),
        _fixture("serpapi_google_jobs.json"),
    )

    _provider(fetch, max_pages=2).search(JobQuery(keywords="desarrollador"))

    assert fetch.calls == 2


# ---------------------------------------------------------------------------
# get_detail().
# ---------------------------------------------------------------------------


def test_the_detail_is_answered_from_the_last_search() -> None:
    """The result of the engine already carries the description: the
    detail costs no request."""
    fetch = RecordingFetch()
    provider = _provider(fetch)
    postings = provider.search(JobQuery(keywords="desarrollador"))
    calls = len(fetch.urls)

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert detail.id == postings[0].id
    assert detail.title == "Desarrollador Backend Java"
    assert len(fetch.urls) == calls


def test_the_detail_publishes_the_description() -> None:
    provider = _provider(RecordingFetch())
    postings = provider.search(JobQuery(keywords="desarrollador"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert detail.description is not None
    assert "Spring Boot" in detail.description


def test_an_unknown_id_is_answered_with_none_and_costs_no_request() -> None:
    fetch = RecordingFetch()
    provider = _provider(fetch)
    provider.search(JobQuery(keywords="desarrollador"))
    calls = len(fetch.urls)

    assert provider.get_detail("NOT-A-KNOWN-ID") is None
    assert len(fetch.urls) == calls


# ---------------------------------------------------------------------------
# Throttling and failures.
# ---------------------------------------------------------------------------


def test_a_throttled_search_raises_job_search_throttled() -> None:
    """The quota of the free tier is monthly: a retry would spend
    another credit and fail the same way."""
    fetch = RecordingFetch(error=_http_error(429))

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert fetch.calls == 1


def test_an_invalid_key_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=_http_error(401))

    with pytest.raises(JobSearchError) as excinfo:
        _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert not isinstance(excinfo.value, JobSearchThrottled)


def test_another_http_status_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=_http_error(500))

    with pytest.raises(JobSearchError) as excinfo:
        _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert not isinstance(excinfo.value, JobSearchThrottled)


def test_a_network_failure_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=urllib.error.URLError("no route"))

    with pytest.raises(JobSearchError):
        _provider(fetch).search(JobQuery(keywords="desarrollador"))


def test_an_answer_that_is_not_json_is_a_job_search_error() -> None:
    fetch = RecordingFetch(body="<html>not json</html>")

    with pytest.raises(JobSearchError):
        _provider(fetch).search(JobQuery(keywords="desarrollador"))


def test_an_answer_without_results_is_an_empty_list() -> None:
    fetch = RecordingFetch(body=json.dumps({"job_results": []}))

    assert _provider(fetch).search(JobQuery(keywords="desarrollador")) == []


# ---------------------------------------------------------------------------
# The time budget.
# ---------------------------------------------------------------------------


def test_the_documented_budget_leaves_room_for_the_whole_chain() -> None:
    from adapters.jobs.serpapi_provider import (
        DEFAULT_BUDGET_SECONDS,
        DEFAULT_TIMEOUT_SECONDS,
    )

    assert DEFAULT_TIMEOUT_SECONDS <= DEFAULT_BUDGET_SECONDS
    assert DEFAULT_BUDGET_SECONDS * 2 <= 60.0


def test_a_throttled_provider_gives_up_inside_its_budget() -> None:
    from adapters.jobs.serpapi_provider import (
        DEFAULT_BUDGET_SECONDS,
        DEFAULT_TIMEOUT_SECONDS,
    )

    clock = FakeClock()
    delays: list[float] = []

    def fetch(url: str) -> str:
        clock.advance(DEFAULT_TIMEOUT_SECONDS)
        raise _http_error(429)

    provider = SerpApiJobProvider(
        api_key=API_KEY,
        fetch=fetch,
        now=lambda: NOW,
        clock=clock,
        sleep=delays.append,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="desarrollador"))

    assert delays == []
    assert clock.value <= DEFAULT_BUDGET_SECONDS


# ---------------------------------------------------------------------------
# The session.
# ---------------------------------------------------------------------------


def test_the_session_keeps_the_timeout_it_was_given() -> None:
    session = SerpApiSession(timeout=5.0)

    assert session.timeout == 5.0
