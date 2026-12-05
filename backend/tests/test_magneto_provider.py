"""
Tests for the Magneto365 Colombia provider.

The board is scraped from the markup captured under ``tests/fixtures``:
the listing page of Cali with five real cards and the JSON-LD list of
the page. ``fetch`` is injected, so no test touches the network.
"""

from __future__ import annotations

import re
import sys
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, ".")

from adapters.jobs import magneto_provider
from adapters.jobs.magneto_provider import (
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_RETRY_DELAYS,
    DEFAULT_TIMEOUT_SECONDS,
    MagnetoJobProvider,
    MagnetoSession,
)
from domain.job_posting import JobQuery, JobSearchError, JobSearchThrottled

FIXTURES = Path(__file__).parent / "fixtures"

NOW = datetime(2026, 12, 4, 12, 0, 0)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class RecordingFetch:
    """Fetch stub that answers with one body and records the URLs."""

    def __init__(self, body: str | None = None, error: Exception | None = None) -> None:
        self.body = body if body is not None else _fixture("magneto_search.html")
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

    The listing and the detail page are different documents, so the stub
    answers each one with its own body.
    """

    def __init__(self, detail: str | None = None) -> None:
        self.detail = detail if detail is not None else _detail_page()
        self.urls: list[str] = []

    @property
    def calls(self) -> int:
        return len(self.urls)

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        if "/co/empleos/" in url:
            return self.detail
        return _fixture("magneto_search.html")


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
        url="https://www.magneto365.com", code=code, msg="error", hdrs=None, fp=None
    )


def _provider(fetch, **kwargs) -> MagnetoJobProvider:
    """A provider that never waits: the retry delays are injected."""
    options: dict[str, object] = {
        "fetch": fetch,
        "now": lambda: NOW,
        "sleep": lambda _seconds: None,
        "retry_delays": (0.0,),
    }
    options.update(kwargs)
    return MagnetoJobProvider(**options)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The listing of a card, written by hand for the pages the fixture does
# not have (the fixture holds five cards, the board publishes twenty).
# ---------------------------------------------------------------------------


def _card(
    job_id: int,
    title: str,
    company: str = "ACME S.A.S",
    contract: str = "Término indefinido",
    salary: str = "$ 1.500.000",
    city: str = "Cali",
    link: bool = True,
) -> str:
    """Return a card of the shape the board publishes."""
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    href = (
        f' href="https://www.magneto365.com/co/empleos/{slug}-{job_id}" title="{title}"'
        if link
        else ""
    )
    return (
        '<article tabindex="0" role="button" class="mg_job_card_desktop_x">'
        '<span class="mg_job_card_desktop_x_published_y"></span>'
        f'<h2 class="mg_job_card_desktop_x_text"><a{href}>{title}</a></h2>'
        f'<h3 class="mg_job_card_desktop_x_text">{company} | {contract}</h3>'
        f'<p class="mg_job_card_desktop_x_text">{salary}</p>'
        f'<p class="mg_job_card_desktop_x_text">{city}</p>'
        "</article>"
    )


def _page(cards: list[str]) -> str:
    """Return a listing page with the cards it is given."""
    return "<html><body><div>" + "".join(cards) + "</div></body></html>"


def _detail_page(description: str = "Se busca un operador de tienda en Cali.") -> str:
    """Return a detail page: the board renders it in the browser, so the
    only thing the server sends is the description of the offer."""
    return (
        "<html><head>"
        f'<meta name="description" content="{description}">'
        "</head><body><div id=\"__next\"></div></body></html>"
    )


# ---------------------------------------------------------------------------
# search(): the URL.
# ---------------------------------------------------------------------------


def test_the_search_url_is_the_listing_of_the_city() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="desarrollador", location="Cali"))

    assert fetch.urls == [
        "https://www.magneto365.com/co/trabajos/ofertas-empleo-en-cali"
    ]


def test_the_city_is_the_first_part_of_the_location() -> None:
    """The board publishes one listing per city, so "Cali, Valle del
    Cauca" is the city of Cali."""
    fetch = RecordingFetch()
    _provider(fetch).search(
        JobQuery(keywords="desarrollador", location="Cali, Valle del Cauca")
    )

    assert fetch.urls == [
        "https://www.magneto365.com/co/trabajos/ofertas-empleo-en-cali"
    ]


def test_the_d_c_of_bogota_is_not_part_of_the_city() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="desarrollador", location="Bogotá D.C."))

    assert fetch.urls == [
        "https://www.magneto365.com/co/trabajos/ofertas-empleo-en-bogota"
    ]


def test_the_accents_of_the_city_are_dropped() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="desarrollador", location="Medellín"))

    assert fetch.urls == [
        "https://www.magneto365.com/co/trabajos/ofertas-empleo-en-medellin"
    ]


def test_a_search_without_a_city_uses_the_national_listing() -> None:
    fetch = RecordingFetch()
    _provider(fetch).search(JobQuery(keywords="desarrollador"))

    assert fetch.urls == [
        "https://www.magneto365.com/co/trabajos/ofertas-empleo"
    ]


# ---------------------------------------------------------------------------
# search(): the cards.
# ---------------------------------------------------------------------------


def test_every_card_of_the_fixture_is_parsed() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="oferta"))

    assert [posting.id for posting in postings] == [
        "1167036",
        "1166990",
        "1166979",
        "1166959",
        "1166792",
    ]
    assert all(posting.source == "magneto" for posting in postings)


def test_a_card_publishes_its_title_company_and_location() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="oferta"))

    first = postings[0]
    assert first.title == "Operador De Tienda Ara- Cali, Valle del Cauca"
    assert first.company == "Ara"
    assert first.location == "Cali"


def test_a_card_publishes_the_url_of_its_offer() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="oferta"))

    assert postings[0].url == (
        "https://www.magneto365.com/co/empleos/"
        "operador-de-tienda-ara-cali-valle-del-cauca-1167036"
    )


def test_the_criteria_of_a_card_are_the_company_the_contract_and_the_salary() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="oferta"))

    assert postings[0].criteria == {
        "Empresa": "Ara",
        "Tipo de contrato": "termino_indefinido",
        "Salario": "$ 1.750.000 a $ 2.000.000",
    }


def test_the_salary_of_a_card_is_normalized() -> None:
    """The board writes "$ 2.258.000, ": the criteria publish the amount
    the way the country writes it."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="oferta"))

    assert postings[1].criteria["Salario"] == "$ 2.258.000"


def test_a_card_without_an_amount_publishes_the_wording_of_the_board() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="oferta"))

    assert postings[3].criteria["Salario"] == "Salario a convenir"


def test_the_contract_of_a_card_is_read_from_the_heading() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="oferta"))

    assert postings[1].criteria["Tipo de contrato"] == "obra_o_labor"
    assert postings[2].criteria["Tipo de contrato"] == "termino_fijo"


def test_the_listing_publishes_no_date() -> None:
    """The "published" span of a card is empty in the server-rendered
    page (the browser fills it in): the date of a posting of the listing
    is unknown, and an unknown date is never mistaken for a recent one.
    """
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="oferta"))

    assert all(posting.age_text is None for posting in postings)
    assert all(posting.posted_at is None for posting in postings)


def test_a_card_without_a_link_takes_its_url_from_the_item_list_of_the_page() -> None:
    """The page publishes the URL of every posting in its JSON-LD list,
    in the same order: it is the cross-check of the cards."""
    card = _card(4242, "Oferta sin enlace", link=False)
    body = (
        "<html><body><div>"
        + card
        + "</div>"
        '<script id="ItemList" type="application/ld+json">'
        '{"@type":"ItemList","itemListElement":['
        '{"@type":"ListItem","position":1,'
        '"url":"https://www.magneto365.com/co/empleos/oferta-sin-enlace-4242"}'
        "]}</script></body></html>"
    )

    postings = _provider(RecordingFetch(body=body)).search(JobQuery(keywords="oferta"))

    assert postings[0].url == (
        "https://www.magneto365.com/co/empleos/oferta-sin-enlace-4242"
    )
    assert postings[0].id == "4242"


# ---------------------------------------------------------------------------
# search(): the role.
# ---------------------------------------------------------------------------


def test_the_cards_are_filtered_by_the_role() -> None:
    """The board has no role in its URLs: its own search box filters the
    loaded cards, and the provider puts the postings of the role first."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="conductor"))

    assert [posting.id for posting in postings][:2] == ["1166990", "1166979"]


def test_the_postings_of_the_role_come_before_the_rest_of_the_city() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="conductor"))

    assert [posting.id for posting in postings] == [
        "1166990",
        "1166979",
        "1167036",
        "1166959",
        "1166792",
    ]


def test_a_role_that_no_card_names_answers_with_the_city() -> None:
    """The board does not publish the role of a posting in its URLs, so a
    city whose newest postings hold no offer of that role still answers
    with the city."""
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="desarrollador"))

    assert len(postings) == 5


def test_the_role_does_not_need_the_accents() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="charcutería"))

    assert postings[0].id == "1166959"


def test_a_query_without_words_keeps_every_card() -> None:
    postings = _provider(RecordingFetch()).search(JobQuery(keywords="de la"))

    assert len(postings) == 5


# ---------------------------------------------------------------------------
# search(): the pages.
# ---------------------------------------------------------------------------


def test_the_next_page_is_asked_with_the_paginator() -> None:
    """The board paginates with ``?paginator[page]=N``, the parameter its
    ``robots.txt`` allows explicitly."""
    page_one = _page([_card(index, f"Oferta {index}") for index in range(1, 21)])
    page_two = _page([_card(index, f"Oferta {index}") for index in range(21, 23)])
    fetch = SequenceFetch(page_one, page_two)

    postings = _provider(fetch).search(JobQuery(keywords="oferta", location="Cali"))

    assert fetch.urls == [
        "https://www.magneto365.com/co/trabajos/ofertas-empleo-en-cali",
        "https://www.magneto365.com/co/trabajos/ofertas-empleo-en-cali?paginator[page]=2",
    ]
    assert len(postings) == 22


def test_the_postings_of_two_pages_are_deduplicated_by_id() -> None:
    page_one = _page([_card(index, f"Oferta {index}") for index in range(1, 21)])
    page_two = _page([_card(index, f"Oferta {index}") for index in range(1, 21)])
    fetch = SequenceFetch(page_one, page_two)

    postings = _provider(fetch).search(JobQuery(keywords="oferta", location="Cali"))

    assert len(postings) == 20
    assert len({posting.id for posting in postings}) == 20


def test_the_results_are_capped() -> None:
    page_one = _page([_card(index, f"Oferta {index}") for index in range(1, 21)])

    postings = _provider(RecordingFetch(body=page_one), max_results=3).search(
        JobQuery(keywords="oferta", location="Cali")
    )

    assert len(postings) == 3


def test_a_failure_in_a_later_page_does_not_lose_the_search() -> None:
    page_one = _page([_card(index, f"Oferta {index}") for index in range(1, 21)])
    fetch = SequenceFetch(page_one, _http_error(500))

    postings = _provider(fetch).search(JobQuery(keywords="oferta", location="Cali"))

    assert len(postings) == 20


# ---------------------------------------------------------------------------
# get_detail().
# ---------------------------------------------------------------------------


def test_the_detail_is_resolved_from_the_url_of_the_card() -> None:
    fetch = BoardFetch()
    provider = _provider(fetch)
    postings = provider.search(JobQuery(keywords="oferta"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert fetch.urls[-1] == postings[0].url


def test_the_detail_publishes_the_description_of_the_page() -> None:
    provider = _provider(BoardFetch())
    postings = provider.search(JobQuery(keywords="oferta"))

    detail = provider.get_detail(postings[0].id)

    assert detail is not None
    assert detail.id == postings[0].id
    assert detail.description == "Se busca un operador de tienda en Cali."
    assert detail.source == "magneto"


def test_a_page_without_a_description_is_answered_with_none() -> None:
    """The board renders the offer in the browser: a page that offers
    nothing must not produce a posting out of nothing."""
    provider = _provider(BoardFetch(detail="<html><body></body></html>"))
    postings = provider.search(JobQuery(keywords="oferta"))

    assert provider.get_detail(postings[0].id) is None


def test_an_unknown_id_is_answered_with_none_and_costs_no_request() -> None:
    fetch = BoardFetch()
    provider = _provider(fetch)
    provider.search(JobQuery(keywords="oferta"))
    calls = len(fetch.urls)

    assert provider.get_detail("NOT-A-KNOWN-ID") is None
    assert len(fetch.urls) == calls


def test_a_missing_page_is_answered_with_none() -> None:
    fetch = SequenceFetch(_fixture("magneto_search.html"), _http_error(404))
    provider = _provider(fetch)
    postings = provider.search(JobQuery(keywords="oferta"))

    assert provider.get_detail(postings[0].id) is None


# ---------------------------------------------------------------------------
# Throttling.
# ---------------------------------------------------------------------------


def test_a_throttled_search_raises_job_search_throttled() -> None:
    fetch = RecordingFetch(error=_http_error(429))

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="oferta"))


def test_a_throttled_search_is_retried_before_the_error_travels() -> None:
    fetch = RecordingFetch(error=_http_error(999))

    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(JobQuery(keywords="oferta"))

    # One short retry: a throttled board must be handed over to the
    # next provider of the chain at once.
    assert len(fetch.urls) == 2


def test_a_throttled_request_is_retried_and_can_succeed() -> None:
    fetch = SequenceFetch(_http_error(429), _fixture("magneto_search.html"))

    postings = _provider(fetch).search(JobQuery(keywords="oferta"))

    assert len(postings) == 5
    assert fetch.calls == 2


def test_the_retries_wait_between_them() -> None:
    delays: list[float] = []
    fetch = SequenceFetch(_http_error(429), _fixture("magneto_search.html"))
    provider = MagnetoJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        sleep=delays.append,
        retry_delays=(1.0,),
    )

    provider.search(JobQuery(keywords="oferta"))

    assert delays == [1.0]


def test_another_http_status_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=_http_error(500))

    with pytest.raises(JobSearchError) as excinfo:
        _provider(fetch).search(JobQuery(keywords="oferta"))

    assert not isinstance(excinfo.value, JobSearchThrottled)
    assert len(fetch.urls) == 1


def test_a_network_failure_is_a_job_search_error() -> None:
    fetch = RecordingFetch(error=urllib.error.URLError("no route"))

    with pytest.raises(JobSearchError):
        _provider(fetch).search(JobQuery(keywords="oferta"))


# ---------------------------------------------------------------------------
# The time budget.
# ---------------------------------------------------------------------------


def test_the_default_is_one_short_retry() -> None:
    assert DEFAULT_RETRY_DELAYS == (2.0,)


def test_the_documented_budget_leaves_room_for_the_whole_chain() -> None:
    """Two providers of the chain, 20 s each: the chain answers in 40 s,
    under the 60 s the front waits."""
    assert DEFAULT_TIMEOUT_SECONDS <= DEFAULT_BUDGET_SECONDS
    assert DEFAULT_BUDGET_SECONDS * 2 <= 60.0


def test_a_throttled_provider_gives_up_inside_its_budget() -> None:
    clock = FakeClock()
    delays: list[float] = []

    def fetch(url: str) -> str:
        clock.advance(DEFAULT_TIMEOUT_SECONDS)
        raise _http_error(429)

    provider = MagnetoJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        clock=clock,
        sleep=delays.append,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
    )

    with pytest.raises(JobSearchThrottled):
        provider.search(JobQuery(keywords="oferta"))

    assert delays == []
    assert clock.value <= DEFAULT_BUDGET_SECONDS


def test_a_request_is_not_started_when_the_budget_is_spent() -> None:
    """The request eats the whole budget: the walk of the pages stops
    instead of starting a request that could only blow the budget."""
    clock = FakeClock()
    urls: list[str] = []

    def fetch(url: str) -> str:
        urls.append(url)
        clock.advance(DEFAULT_BUDGET_SECONDS)
        return _page([_card(index, f"Oferta {index}") for index in range(1, 21)])

    provider = MagnetoJobProvider(
        fetch=fetch,
        now=lambda: NOW,
        clock=clock,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
    )

    postings = provider.search(JobQuery(keywords="oferta", location="Cali"))

    assert len(urls) == 1
    assert len(postings) == 20


# ---------------------------------------------------------------------------
# The identity of the client.
# ---------------------------------------------------------------------------


def test_the_provider_claims_to_be_a_browser_and_not_a_blocked_scraper() -> None:
    """The ``robots.txt`` of the board names the scrapers it blocks: the
    provider sends a plain browser and never claims to be one of them."""
    agent = magneto_provider._USER_AGENT.lower()

    assert "mozilla/5.0" in agent
    for blocked in ("jobdigger", "buscaempleoefectivo", "jobrapido", "kitempleo", "scrapy"):
        assert blocked not in agent


def test_the_session_sends_the_browser_identity() -> None:
    session = MagnetoSession(timeout=5.0)

    assert session.timeout == 5.0
    assert magneto_provider._ACCEPT_LANGUAGE.startswith("es-CO")
