"""
Tests for the Computrabajo Colombia provider.

The board is scraped from the markup captured under ``tests/fixtures``:
the search page with three real offer cards and the offer page of the
first of them. ``fetch`` is injected, so no test touches the network.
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

from adapters.jobs.computrabajo_provider import (
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_RETRY_DELAYS,
    DEFAULT_TIMEOUT_SECONDS,
    ComputrabajoJobProvider,
    ComputrabajoSession,
)
from domain.job_posting import JobQuery, JobSearchError, JobSearchThrottled

FIXTURES = Path(__file__).parent / "fixtures"

NOW = datetime(2026, 12, 4, 12, 0, 0)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class RecordingFetch:
    """Fetch stub that answers with one body and records the URLs."""

    def __init__(self, body: str | None = None, error: Exception | None = None) -> None:
        self.body = body if body is not None else _fixture("computrabajo_search.html")
        self.error = error
        self.urls: list[str] = []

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


class BoardFetch:
    """Fetch stub that answers with the page the URL asks for.

    The search page and the offer page are different documents, so the
    stub answers each one with its own fixture.
    """

    def __init__(self) -> None:
        self.urls: list[str] = []

    @property
    def calls(self) -> int:
        return len(self.urls)

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        if "/ofertas-de-trabajo/" in url:
            return _fixture("computrabajo_detail.html")
        return _fixture("computrabajo_search.html")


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


def _provider(fetch, **kwargs) -> ComputrabajoJobProvider:
    """A provider that never waits: the retry delays are injected."""
    options: dict[str, object] = {
        "fetch": fetch,
        "now": lambda: NOW,
        "sleep": lambda _seconds: None,
        "retry_delays": (0.0,),
    }
    options.update(kwargs)
    return ComputrabajoJobProvider(**options)  # type: ignore[arg-type]


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://co.computrabajo.com", code=code, msg="error", hdrs=None, fp=None
    )


# ---------------------------------------------------------------------------
# search(): the URL.
# ---------------------------------------------------------------------------


def test_the_search_url_is_the_one_of_the_board() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="desarrollador", location="Cali"))

    assert fetch.urls == [
        "https://co.computrabajo.com/trabajo-de-desarrollador-en-cali"
    ]


def test_a_search_without_a_city_has_no_city_part() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert fetch.urls == ["https://co.computrabajo.com/trabajo-de-desarrollador"]


def test_the_role_and_the_city_are_slugified() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(
        JobQuery(keywords="Desarrollador de Software", location="Cali, Valle del Cauca")
    )

    assert fetch.urls == [
        "https://co.computrabajo.com/trabajo-de-desarrollador-de-software-en-cali-valle-del-cauca"
    ]


def test_the_slug_drops_the_accents_and_the_punctuation() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="Diseñador Gráfico (Senior)"))

    assert fetch.urls == [
        "https://co.computrabajo.com/trabajo-de-disenador-grafico-senior"
    ]


# ---------------------------------------------------------------------------
# search(): the cards.
# ---------------------------------------------------------------------------


def test_every_card_of_the_fixture_is_parsed() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert [posting.id for posting in postings] == [
        "C06912C1439B48A661373E686DCF3405",
        "B4625FE3F751410961373E686DCF3405",
        "AD0F81267FB4361361373E686DCF3405",
    ]
    assert all(posting.source == "computrabajo" for posting in postings)


def test_a_card_publishes_its_title_company_and_location() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    first = postings[0]
    assert first.title == "Ejecutivo(a) Comercial B2B"
    assert first.company == "Aitalent"
    assert first.location == "Cali, Valle del Cauca"


def test_a_card_publishes_the_url_of_its_offer() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].url == (
        "https://co.computrabajo.com/ofertas-de-trabajo/"
        "oferta-de-trabajo-de-ejecutivoa-comercial-b2b-desarrolladora-de-negocios-"
        "en-cali-C06912C1439B48A661373E686DCF3405"
    )


def test_a_hidden_company_is_read_from_the_plain_text() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[2].company == "Importante empresa del sector"


def test_the_age_of_a_card_is_resolved_against_the_clock() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].age_text == "Hace 2 horas"
    assert postings[0].posted_at == datetime(2026, 12, 4, 10, 0)
    assert postings[1].posted_at == datetime(2026, 12, 4, 2, 0)


def test_the_single_word_age_of_the_board_is_understood() -> None:
    """"Ayer" is how the board says "one day ago": the shared parser knows
    it, so the posting gets a real date instead of an unknown one."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[2].age_text == "Ayer"
    assert postings[2].posted_at == datetime(2026, 12, 3, 12, 0)


def test_a_date_with_an_html_entity_is_understood() -> None:
    body = (
        "<article class='box_offer' data-id='X1'>"
        "<a class='js-o-link fc_base' href='/ofertas-de-trabajo/x-X1'>Dev</a>"
        "<p class='fs13 fc_aux mt15'>Hace 3 d&#xED;as</p>"
        "</article>"
    )
    posting = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="dev"))[0]

    assert posting.age_text == "Hace 3 días"
    assert posting.posted_at == datetime(2026, 12, 1, 12, 0)


def test_a_singular_age_is_understood() -> None:
    body = (
        "<article class='box_offer' data-id='X1'>"
        "<a class='js-o-link fc_base' href='/ofertas-de-trabajo/x-X1'>Dev</a>"
        "<p class='fs13 fc_aux mt15'>Hace 2 hora</p>"
        "</article>"
    )
    posting = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="dev"))[0]

    assert posting.posted_at == datetime(2026, 12, 4, 10, 0)


def test_the_modality_and_the_salary_of_a_card_are_published_as_criteria() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert postings[0].criteria == {
        "Modalidad": "Presencial y remoto",
        "Salario": "$ 2.600.000,00 (Mensual)",
    }


def test_a_card_without_a_modality_publishes_no_modality() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert "Modalidad" not in postings[1].criteria


def test_the_modality_of_a_card_is_read_by_the_modality_filter() -> None:
    """The card publishes "Presencial y remoto": that is a hybrid
    scheme, not an unknown one."""
    from domain.job_modality import detect_modality

    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    detected = detect_modality(
        title=postings[0].title,
        location=postings[0].location,
        description=postings[0].description,
        criteria=postings[0].criteria,
    )
    assert detected == "hybrid"


def test_the_results_are_capped() -> None:
    provider = _provider(RecordingFetch(), max_results=2)
    postings = provider.search(JobQuery(keywords="desarrollador"))

    assert len(postings) == 2


# ---------------------------------------------------------------------------
# get_detail().
# ---------------------------------------------------------------------------


def test_the_detail_is_resolved_from_the_url_of_the_card() -> None:
    fetch = BoardFetch()
    provider = _provider(fetch)
    postings = provider.search(JobQuery(keywords="desarrollador"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert fetch.urls[-1] == postings[0].url


def test_the_detail_publishes_the_offer() -> None:
    provider = _provider(BoardFetch())
    postings = provider.search(JobQuery(keywords="desarrollador"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert detail.id == postings[0].id
    assert detail.title == "Ejecutivo(a) Comercial B2B - Desarrollador(a) de Negocios"
    assert detail.company == "Aitalent"
    assert detail.location == "Cali, Valle del Cauca"
    assert detail.source == "computrabajo"


def test_the_detail_publishes_the_description() -> None:
    provider = _provider(BoardFetch())
    postings = provider.search(JobQuery(keywords="desarrollador"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert detail.description is not None
    assert "Importante y reconocida compañía" in detail.description
    assert "Misión y responsabilidades del cargo" in detail.description


def test_the_detail_publishes_the_attributes_of_the_offer() -> None:
    provider = _provider(BoardFetch())
    postings = provider.search(JobQuery(keywords="desarrollador"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert detail.criteria["Salario"] == "$ 2.600.000,00 (Mensual)"
    assert detail.criteria["Tipo de contrato"] == "Contrato a término indefinido"
    assert detail.criteria["Jornada"] == "Tiempo Completo"
    assert detail.criteria["Modalidad"] == "Presencial y remoto"
    assert "Educación mínima" in detail.criteria["Requisitos"]
    assert "salesman" in detail.criteria["Palabras clave"]


def test_the_detail_resolves_its_date_against_the_clock() -> None:
    provider = _provider(BoardFetch())
    postings = provider.search(JobQuery(keywords="desarrollador"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert detail.age_text == "Hace 3 horas (actualizada)"
    assert detail.posted_at == datetime(2026, 12, 4, 9, 0)


def test_an_unknown_id_is_answered_with_none_and_costs_no_request() -> None:
    fetch = RecordingFetch()
    provider = _provider(fetch)
    provider.search(JobQuery(keywords="desarrollador"))
    calls = len(fetch.urls)

    assert provider.get_detail("NOT-A-KNOWN-ID") is None
    assert len(fetch.urls) == calls


def test_a_missing_offer_is_answered_with_none() -> None:
    fetch = SequenceFetch(
        _fixture("computrabajo_search.html"),
        _http_error(404),
    )
    provider = _provider(fetch)
    postings = provider.search(JobQuery(keywords="desarrollador"))

    assert provider.get_detail(postings[0].id) is None


# ---------------------------------------------------------------------------
# Throttling.
# ---------------------------------------------------------------------------


def test_a_throttled_search_raises_job_search_throttled() -> None:
    fetch = RecordingFetch(error=_http_error(429))

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="desarrollador"))


def test_a_throttled_search_is_retried_before_the_error_travels() -> None:
    fetch = RecordingFetch(error=_http_error(999))

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="desarrollador"))

    # One short retry: a throttled board must be handed over to the
    # next provider of the chain at once.
    assert len(fetch.urls) == 2


def test_a_throttled_request_is_retried_and_can_succeed() -> None:
    fetch = SequenceFetch(_http_error(429), _fixture("computrabajo_search.html"))

    postings = _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert len(postings) == 3
    assert fetch.calls == 2


def test_the_retries_wait_between_them() -> None:
    delays: list[float] = []
    fetch = SequenceFetch(_http_error(429), _fixture("computrabajo_search.html"))
    provider = ComputrabajoJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        sleep=delays.append,
        retry_delays=(1.0,),
    )

    provider.search(JobQuery(keywords="desarrollador"))

    assert delays == [1.0]


# ---------------------------------------------------------------------------
# The time budget.
# ---------------------------------------------------------------------------


def test_the_default_is_one_short_retry() -> None:
    assert DEFAULT_RETRY_DELAYS == (2.0,)

    fetch = RecordingFetch(error=_http_error(429))
    provider = ComputrabajoJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        sleep=lambda _seconds: None,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="desarrollador"))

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
    provider = ComputrabajoJobProvider(
        fetch=_throttled_fetch(clock, duration=DEFAULT_TIMEOUT_SECONDS),
        now=lambda: NOW,
        clock=clock,
        sleep=delays.append,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="desarrollador"))

    assert delays == []
    assert clock.value <= DEFAULT_BUDGET_SECONDS


def test_the_worst_case_of_a_throttled_provider_is_inside_its_budget() -> None:
    """Even when the board answers fast, the provider never spends more
    than its budget: one retry plus one request."""
    clock = FakeClock()
    provider = ComputrabajoJobProvider(
        fetch=_throttled_fetch(clock, duration=0.1),
        now=lambda: NOW,
        clock=clock,
        sleep=clock.advance,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="desarrollador"))

    assert clock.value == pytest.approx(0.1 + DEFAULT_RETRY_DELAYS[0] + 0.1)
    assert clock.value <= DEFAULT_BUDGET_SECONDS


def test_another_http_status_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=_http_error(500))

    with pytest.raises(JobSearchError) as excinfo:
        _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert not isinstance(excinfo.value, JobSearchThrottled)
    # A server error is not a throttle: it is not worth retrying.
    assert len(fetch.urls) == 1


def test_a_network_failure_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=urllib.error.URLError("no route"))

    with pytest.raises(JobSearchError):
        _provider(fetch).search(JobQuery(keywords="desarrollador"))


# ---------------------------------------------------------------------------
# The session and the factory.
# ---------------------------------------------------------------------------


def test_the_session_keeps_one_cookie_jar() -> None:
    session = ComputrabajoSession(timeout=5.0)

    processors = [
        handler
        for handler in session.opener.handlers
        if isinstance(handler, urllib.request.HTTPCookieProcessor)
    ]
    assert processors
    assert processors[0].cookiejar is session.cookie_jar
    assert isinstance(session.cookie_jar, http.cookiejar.CookieJar)


def test_the_provider_is_registered_in_the_factory(monkeypatch) -> None:
    from adapters.jobs.factory import build_job_search_providers

    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.setenv("JOB_SEARCH_PROVIDERS", "computrabajo,linkedin_guest")

    providers = build_job_search_providers()

    assert [provider.provider_name for provider in providers] == [
        "computrabajo",
        "linkedin_guest",
    ]


def test_the_factory_builds_the_chain_in_any_order(monkeypatch) -> None:
    from adapters.jobs.factory import build_job_search_providers

    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.setenv("JOB_SEARCH_PROVIDERS", "linkedin_guest,computrabajo")

    providers = build_job_search_providers()

    assert [provider.provider_name for provider in providers] == [
        "linkedin_guest",
        "computrabajo",
    ]


def test_the_default_chain_is_linkedin_first_and_computrabajo_as_the_fallback(
    monkeypatch,
) -> None:
    """LinkedIn is the source the user asked for; the Colombian boards are
    the automatic fallbacks for when it throttles, cheapest and most local
    first."""
    from adapters.jobs.factory import build_job_search_providers

    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.delenv("JOB_SEARCH_PROVIDERS", raising=False)

    providers = build_job_search_providers()

    assert [provider.provider_name for provider in providers] == [
        "linkedin_guest",
        "computrabajo",
        "magneto",
        "getonboard",
        "buscotrabajo",
    ]
    assert len(providers) == 5


# ---------------------------------------------------------------------------
# The budget of details.
# ---------------------------------------------------------------------------


def test_the_provider_declares_its_detail_budget() -> None:
    """The listing of the board is fast (twenty postings in 0.71 s) and
    it does not throttle: the detail of the postings that look closest
    to the CV is worth a request."""
    assert ComputrabajoJobProvider.detail_fetch_budget == 12
