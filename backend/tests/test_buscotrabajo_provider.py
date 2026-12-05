"""
Tests for the BuscoTrabajo provider.

BuscoTrabajo is a keyless aggregator: it publishes the postings of the
Colombian boards under one API. The answer is read from the fixture
captured under ``tests/fixtures``, with the shape of a real answer of
its API. ``fetch`` is injected, so no test touches the network and no
test spends a credit of the (very small) free quota.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, ".")

from adapters.jobs.buscotrabajo_provider import BuscoTrabajoJobProvider, BuscoTrabajoSession
from domain.job_posting import JobQuery, JobSearchError, JobSearchThrottled

FIXTURES = Path(__file__).parent / "fixtures"

NOW = datetime(2026, 12, 4, 12, 0, 0)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _params(url: str) -> dict[str, str]:
    """Return the parameters of a URL, decoded."""
    return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))


class RecordingFetch:
    """Fetch stub that answers with one body and records the URLs."""

    def __init__(self, body: str | None = None, error: Exception | None = None) -> None:
        self.body = body if body is not None else _fixture("buscotrabajo_jobs.json")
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
        url="https://buscotrabajo.co", code=code, msg="error", hdrs=None, fp=None
    )


def _provider(fetch, **kwargs) -> BuscoTrabajoJobProvider:
    """A provider that never waits: the clock and the delays are injected."""
    options: dict[str, object] = {
        "fetch": fetch,
        "now": lambda: NOW,
        "sleep": lambda _seconds: None,
    }
    options.update(kwargs)
    return BuscoTrabajoJobProvider(**options)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# search(): the URL.
# ---------------------------------------------------------------------------


def test_the_search_asks_the_api_of_the_aggregator() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert fetch.urls[0].startswith("https://buscotrabajo.co/api/v1/jobs?")
    params = _params(fetch.urls[0])
    assert params["search"] == "desarrollador"
    assert params["country"] == "CO"


def test_the_city_of_the_query_filters_the_answer_by_the_api() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(
        JobQuery(keywords="desarrollador", location="Cali, Valle del Cauca")
    )

    assert _params(fetch.urls[0])["cities"] == "cali"


def test_the_city_is_slugified_without_its_accents() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador", location="Bogotá"))

    assert _params(fetch.urls[0])["cities"] == "bogota"


def test_a_query_without_a_location_sends_no_city() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert "cities" not in _params(fetch.urls[0])


def test_the_window_of_the_query_is_the_freshness_of_the_api() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador", freshness_seconds=86400))

    assert _params(fetch.urls[0])["freshness"] == "24h"


def test_a_window_of_two_days_is_the_window_of_the_api() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador", freshness_seconds=172800))

    assert _params(fetch.urls[0])["freshness"] == "48h"


def test_a_longer_window_is_the_longest_one_the_api_offers() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador", freshness_seconds=604800))

    assert _params(fetch.urls[0])["freshness"] == "7d"


def test_a_query_without_a_window_sends_no_freshness() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert "freshness" not in _params(fetch.urls[0])


def test_the_answer_is_asked_for_three_postings_at_most() -> None:
    """The API caps the page at three postings."""
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert _params(fetch.urls[0])["limit"] == "3"


def test_the_offset_of_the_query_is_the_offset_of_the_api() -> None:
    fetch = RecordingFetch()

    _provider(fetch).search(JobQuery(keywords="desarrollador", start=6))

    assert _params(fetch.urls[0])["offset"] == "6"


# ---------------------------------------------------------------------------
# search(): the normalization.
# ---------------------------------------------------------------------------


def test_every_job_of_the_fixture_is_parsed() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert [posting.title for posting in postings] == [
        "Desarrollador sénior",
        "Desarrollador Node JS / Cali",
        "Desarrollador de Software",
    ]


def test_a_job_publishes_its_title_company_and_location() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].company == "Arcus360"
    assert postings[0].location == "Cali, Valle del Cauca, Colombia"


def test_the_source_is_the_aggregator_and_the_link_is_the_original_posting() -> None:
    """The boards whose postings the aggregator carries require the link
    to the original posting."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert all(posting.source == "buscotrabajo" for posting in postings)
    assert postings[0].url == (
        "https://co.linkedin.com/jobs/view/desarrollador-s%C3%A9nior-at-arcus360-4497305518"
    )


def test_the_board_of_the_posting_is_published_as_the_origin() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].criteria["Origen"] == "LinkedIn"
    assert postings[2].criteria["Origen"] == "Computrabajo"


def test_the_canonical_link_of_the_aggregator_is_published() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].criteria["Enlace original"] == (
        "https://buscotrabajo.co/empleos/47a5b693-8362-4581-83a3-61e3f0e77440/"
        "desarrollador-senior-cali-valle-del-cauca-colombia"
    )


def test_the_salary_is_published_as_a_criterion() -> None:
    """The salary the API publishes as a text is kept as it is."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[1].criteria["Salario"] == "$ 2.800.000 a $ 3.400.000"


def test_a_salary_published_as_amounts_is_formatted_the_colombian_way() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[2].criteria["Salario"] == "$ 2.500.000 a $ 3.500.000"


def test_a_job_without_a_salary_publishes_no_salary() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert "Salario" not in postings[0].criteria


def test_the_technologies_are_published_as_a_criterion() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[2].criteria["Tecnologías"] == "Python | Django | PostgreSQL"


def test_the_requirements_are_published_as_a_criterion() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[1].criteria["Requisitos"] == (
        "Tres años de experiencia con Node JS. | Dominio de bases de datos relacionales."
    )


def test_the_contract_of_the_posting_is_published_as_a_criterion() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[1].criteria["Tipo de contrato"] == "Tiempo completo"


def test_the_date_of_the_posting_is_the_exact_date_of_the_api() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].posted_at == datetime(2026, 12, 3, 17, 29, 29)
    assert postings[0].age_text == "2026-12-03 17:29 UTC"


def test_the_postings_of_another_country_are_dropped() -> None:
    """The API is asked for Colombia, but it can answer with a posting of
    another country: that posting does not belong to the search."""
    body = json.dumps(
        {
            "jobs": [
                {
                    "id": "1",
                    "title": "Desarrollador en Colombia",
                    "company": "Nube",
                    "location": "Cali",
                    "source": "LinkedIn",
                    "publishedAt": "2026-12-03T17:29:29.355Z",
                    "country": "CO",
                    "canonicalUrl": "https://buscotrabajo.co/empleos/1",
                },
                {
                    "id": "2",
                    "title": "Desarrollador en Venezuela",
                    "company": "Nube",
                    "location": "Caracas",
                    "source": "LinkedIn",
                    "publishedAt": "2026-12-03T17:29:29.355Z",
                    "country": "VE",
                    "canonicalUrl": "https://buscotrabajo.co/empleos/2",
                },
            ],
            "pagination": {"limit": 3, "offset": 0, "count": 2, "total": 2, "hasMore": False},
        }
    )

    postings = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="desarrollador"))

    assert [posting.id for posting in postings] == ["1"]


def test_the_listing_does_not_carry_the_whole_description() -> None:
    """The description is kept for the detail: the listing stays light."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert all(posting.description is None for posting in postings)


# ---------------------------------------------------------------------------
# get_detail().
# ---------------------------------------------------------------------------


def test_the_detail_is_answered_from_the_last_search() -> None:
    """The answer of the API already carries the description: the detail
    costs no request."""
    fetch = RecordingFetch()
    provider = _provider(fetch)
    postings = provider.search(JobQuery(keywords="desarrollador"))
    calls = len(fetch.urls)

    detail = provider.get_detail(postings[1].id)

    assert detail is not None
    assert detail.id == postings[1].id
    assert detail.title == "Desarrollador Node JS / Cali"
    assert len(fetch.urls) == calls


def test_the_detail_publishes_the_description() -> None:
    provider = _provider(RecordingFetch())
    postings = provider.search(JobQuery(keywords="desarrollador"))

    detail = provider.get_detail(postings[1].id)

    assert detail is not None
    assert detail.description is not None
    assert "equipo de producto" in detail.description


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
    """The free sample of the API is exhausted after a handful of
    requests: the chain has to move on instead of retrying."""
    fetch = RecordingFetch(error=_http_error(429))

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert fetch.calls == 1


def test_the_quota_answer_of_the_api_is_a_throttle() -> None:
    """The API names the exhausted quota in the body of its answer: that
    answer is a throttle too, not an empty list."""
    body = json.dumps(
        {
            "error": {
                "code": "rate_limit_exceeded",
                "message": "Se alcanzó la cuota o capacidad de la muestra gratuita.",
            }
        }
    )
    fetch = RecordingFetch(body=body)

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="desarrollador"))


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


def test_an_answer_without_jobs_is_an_empty_list() -> None:
    fetch = RecordingFetch(body=json.dumps({"jobs": [], "pagination": {"total": 0}}))

    assert _provider(fetch).search(JobQuery(keywords="desarrollador")) == []


# ---------------------------------------------------------------------------
# The time budget.
# ---------------------------------------------------------------------------


def test_the_documented_budget_leaves_room_for_the_whole_chain() -> None:
    from adapters.jobs.buscotrabajo_provider import (
        DEFAULT_BUDGET_SECONDS,
        DEFAULT_TIMEOUT_SECONDS,
    )

    assert DEFAULT_TIMEOUT_SECONDS <= DEFAULT_BUDGET_SECONDS
    assert DEFAULT_BUDGET_SECONDS * 2 <= 60.0


def test_a_throttled_provider_gives_up_inside_its_budget() -> None:
    from adapters.jobs.buscotrabajo_provider import (
        DEFAULT_BUDGET_SECONDS,
        DEFAULT_TIMEOUT_SECONDS,
    )

    clock = FakeClock()
    delays: list[float] = []

    def fetch(url: str) -> str:
        clock.advance(DEFAULT_TIMEOUT_SECONDS)
        raise _http_error(429)

    provider = BuscoTrabajoJobProvider(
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
    session = BuscoTrabajoSession(timeout=5.0)

    assert session.timeout == 5.0
