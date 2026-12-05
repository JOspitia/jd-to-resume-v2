"""
Tests for :class:`application.services.job_search_service.JobSearchService`.

Providers are fakes: the service is responsible for caching, ordering,
filtering and falling back, and none of that needs the network.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, ".")

from application.services.job_search_service import (
    DEFAULT_PER_PROVIDER_LIMIT,
    JobSearchService,
)
from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled

NOW = datetime(2026, 12, 4, 12, 0, 0)


def _posting(
    job_id: str,
    *,
    title: str = "Senior Python Developer",
    company: str = "Acme",
    location: str = "Cali, Valle del Cauca",
    minutes_ago: int | None = 60,
    url: str | None = None,
    description: str | None = None,
    criteria: dict[str, str] | None = None,
) -> JobPosting:
    return JobPosting(
        id=job_id,
        title=title,
        company=company,
        location=location,
        url=f"https://example.test/{job_id}" if url is None else url,
        source="fake",
        age_text=None if minutes_ago is None else f"Hace {minutes_ago} minutos",
        posted_at=None if minutes_ago is None else NOW - timedelta(minutes=minutes_ago),
        description=description,
        criteria=criteria or {},
    )


class FakeProvider:
    provider_name = "fake"

    #: The real providers declare these: the service reads them.
    cache_ttl_seconds: int | None = None
    max_searches_per_hour: int | None = None
    #: How many details of its postings the provider tolerates per
    #: search. Zero: a fake is never asked for a detail unless the test
    #: says so.
    detail_fetch_budget: int = 0

    def __init__(self, postings=None, error: Exception | None = None, name: str = "fake") -> None:
        self.postings = postings or []
        self.error = error
        self.provider_name = name
        self.queries: list[JobQuery] = []
        self.detail_ids: list[str] = []

    def search(self, query: JobQuery) -> list[JobPosting]:
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        return list(self.postings)

    def get_detail(self, job_id: str) -> JobPosting | None:
        self.detail_ids.append(job_id)
        if self.error is not None:
            raise self.error
        for posting in self.postings:
            if posting.id == job_id:
                return posting
        return None


class DetailProvider(FakeProvider):
    """A provider that can afford a detail and publishes one.

    The details it publishes are the ones of the search: a listing that
    carries no description, and a detail that carries it.
    """

    def __init__(
        self,
        postings=None,
        details: dict[str, JobPosting] | None = None,
        *,
        name: str = "fake",
        detail_error: Exception | None = None,
    ) -> None:
        super().__init__(postings=postings, name=name)
        self.details = dict(details or {})
        self.detail_error = detail_error

    def get_detail(self, job_id: str) -> JobPosting | None:
        self.detail_ids.append(job_id)
        if self.detail_error is not None:
            raise self.detail_error
        if job_id in self.details:
            return self.details[job_id]
        for posting in self.postings:
            if posting.id == job_id:
                return posting
        return None


class FakeClock:
    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class PagingProvider(FakeProvider):
    """A provider that answers a different page on every offset."""

    def __init__(self, page_size: int = 2, name: str = "paging") -> None:
        super().__init__(name=name)
        self.page_size = page_size

    def search(self, query: JobQuery) -> list[JobPosting]:
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        start = query.start
        return [_posting(f"{start + index}") for index in range(self.page_size)]


def _service(
    providers,
    clock: FakeClock | None = None,
    ttl: float = 300.0,
    per_provider_limit: int | None = None,
) -> JobSearchService:
    return JobSearchService(
        providers,
        cache_ttl_seconds=ttl,
        per_provider_limit=per_provider_limit,
        clock=clock or FakeClock(),
        now=lambda: NOW,
    )


# ---------------------------------------------------------------------------
# Ordering.
# ---------------------------------------------------------------------------


def test_results_are_sorted_newest_first() -> None:
    provider = FakeProvider([_posting("old", minutes_ago=600), _posting("new", minutes_ago=5)])
    result = _service([provider]).search("dev")

    assert [p.id for p in result.postings] == ["new", "old"]


def test_postings_without_a_date_sort_last() -> None:
    provider = FakeProvider([_posting("unknown", minutes_ago=None), _posting("known", minutes_ago=5)])
    result = _service([provider]).search("dev")

    assert [p.id for p in result.postings] == ["known", "unknown"]


def test_result_reports_source_and_flags() -> None:
    provider = FakeProvider([_posting("1")], name="linkedin_guest")
    result = _service([provider]).search("dev")

    assert result.source == "linkedin_guest"
    assert result.cached is False
    assert result.stale is False


def test_query_is_forwarded_to_the_provider() -> None:
    provider = FakeProvider([])
    _service([provider]).search("dev", location="Cali", freshness_seconds=604800, start=20)

    assert provider.queries == [
        JobQuery(keywords="dev", location="Cali", freshness_seconds=604800, start=20)
    ]


def test_the_freshness_window_is_rounded_up_to_the_board_bucket() -> None:
    """The board publishes 24 h, 3 d, 7 d and 30 d: a shorter window is
    served by the smallest bucket that covers it."""
    provider = FakeProvider([])
    _service([provider]).search("dev", freshness_seconds=3600)

    assert provider.queries[0].freshness_seconds == 86400


def test_a_window_longer_than_a_month_has_no_cutoff() -> None:
    provider = FakeProvider([])
    _service([provider]).search("dev", freshness_seconds=2592000 + 1)

    assert provider.queries[0].freshness_seconds is None


def test_empty_keywords_are_rejected() -> None:
    with pytest.raises(ValueError):
        _service([FakeProvider()]).search("   ")


def test_no_providers_configured_is_an_error() -> None:
    with pytest.raises(JobSearchError):
        _service([]).search("dev")


# ---------------------------------------------------------------------------
# Cache.
# ---------------------------------------------------------------------------


def test_second_identical_search_is_served_from_cache() -> None:
    provider = FakeProvider([_posting("1")])
    service = _service([provider])

    first = service.search("dev")
    second = service.search("dev")

    assert len(provider.queries) == 1
    assert first.cached is False
    assert second.cached is True
    assert second.postings == first.postings


def test_cache_expires_after_the_ttl() -> None:
    provider = FakeProvider([_posting("1")])
    clock = FakeClock()
    service = _service([provider], clock=clock, ttl=60.0)

    service.search("dev")
    clock.advance(61.0)
    result = service.search("dev")

    assert len(provider.queries) == 2
    assert result.cached is False


def test_different_queries_do_not_share_a_cache_entry() -> None:
    provider = FakeProvider([_posting("1")])
    service = _service([provider])

    service.search("dev", location="Cali")
    service.search("dev", location="Bogotá")

    assert len(provider.queries) == 2


def test_filters_do_not_bust_the_cache() -> None:
    provider = FakeProvider([_posting("1", title="Desarrollador Backend")])
    service = _service([provider])

    service.search("dev", language="es")
    service.search("dev", language="en")

    assert len(provider.queries) == 1


# ---------------------------------------------------------------------------
# Filters.
# ---------------------------------------------------------------------------


def test_language_filter_keeps_only_matching_postings() -> None:
    provider = FakeProvider(
        [
            _posting("es", title="Desarrollador Backend"),
            _posting("en", title="Senior Python Developer"),
            _posting("unknown", title="FullStack"),
        ]
    )
    result = _service([provider]).search("dev", language="es")

    assert [p.id for p in result.postings] == ["es"]


def test_language_filter_any_keeps_everything() -> None:
    provider = FakeProvider([_posting("es", title="Desarrollador"), _posting("en", title="Developer")])
    result = _service([provider]).search("dev", language="any")

    assert len(result.postings) == 2


def test_modality_filter_keeps_only_matching_postings() -> None:
    provider = FakeProvider(
        [
            _posting("remote", title="Backend Developer - Remote Work"),
            _posting("onsite", title="Desarrollador", description="Trabajo presencial en sede."),
            _posting("unknown", title="Desarrollador"),
        ]
    )
    result = _service([provider]).search("dev", modality="remote")

    assert [p.id for p in result.postings] == ["remote"]


def test_modality_filter_drops_postings_with_unknown_modality() -> None:
    provider = FakeProvider([_posting("unknown", title="Desarrollador")])
    result = _service([provider]).search("dev", modality="onsite")

    assert result.postings == []


def test_freshness_filter_drops_older_postings() -> None:
    provider = FakeProvider([_posting("recent", minutes_ago=10), _posting("old", minutes_ago=60 * 48)])
    result = _service([provider]).search("dev", freshness_seconds=3600)

    assert [p.id for p in result.postings] == ["recent"]


def test_freshness_filter_keeps_a_posting_of_today() -> None:
    """The window is rounded up to the 24 h bucket, so a posting of a few
    hours ago is not discarded by a "last hour" filter."""
    provider = FakeProvider([_posting("today", minutes_ago=60 * 4)])
    result = _service([provider]).search("dev", freshness_seconds=3600)

    assert [p.id for p in result.postings] == ["today"]


def test_freshness_filter_keeps_postings_within_the_chosen_bucket() -> None:
    provider = FakeProvider(
        [
            _posting("hour", minutes_ago=30),
            _posting("day", minutes_ago=60 * 20),
            _posting("week", minutes_ago=60 * 24 * 5),
            _posting("month", minutes_ago=60 * 24 * 20),
        ]
    )
    result = _service([provider]).search("dev", freshness_seconds=604800)

    assert [p.id for p in result.postings] == ["hour", "day", "week"]


def test_freshness_filter_keeps_postings_without_a_date() -> None:
    """An unknown date is not an old date: hiding it would silently drop
    results the provider already matched."""
    provider = FakeProvider([_posting("unknown", minutes_ago=None)])
    result = _service([provider]).search("dev", freshness_seconds=3600)

    assert [p.id for p in result.postings] == ["unknown"]


# ---------------------------------------------------------------------------
# Provider failures.
# ---------------------------------------------------------------------------


def test_throttled_provider_falls_back_to_the_next_one() -> None:
    failing = FakeProvider(error=JobSearchThrottled("429"), name="linkedin_guest")
    fallback = FakeProvider([_posting("1")], name="aggregator")
    result = _service([failing, fallback]).search("dev")

    assert result.source == "aggregator"
    assert [p.id for p in result.postings] == ["1"]
    assert failing.queries and fallback.queries


def test_a_throttled_first_provider_hands_over_to_the_second_one() -> None:
    """The chain must not wait for the throttled provider: the first one
    that answers wins, and the answer is the one of the second."""
    throttled = FakeProvider(error=JobSearchThrottled("429"), name="linkedin_guest")
    fallback = FakeProvider([_posting("1")], name="computrabajo")
    result = _service([throttled, fallback]).search("dev")

    assert result.source == "computrabajo"
    assert [p.id for p in result.postings] == ["1"]
    # The throttled provider is asked once and the chain moves on.
    assert len(throttled.queries) == 1
    assert len(fallback.queries) == 1


def test_failing_provider_falls_back_to_the_next_one() -> None:
    failing = FakeProvider(error=JobSearchError("boom"), name="linkedin_guest")
    fallback = FakeProvider([_posting("1")], name="aggregator")
    result = _service([failing, fallback]).search("dev")

    assert result.source == "aggregator"


def test_throttled_without_cache_and_without_fallback_raises() -> None:
    provider = FakeProvider(error=JobSearchThrottled("429"))
    with pytest.raises(JobSearchThrottled):
        _service([provider]).search("dev")


def test_all_providers_failing_raises_the_last_error() -> None:
    first = FakeProvider(error=JobSearchError("first"), name="a")
    second = FakeProvider(error=JobSearchThrottled("second"), name="b")
    with pytest.raises(JobSearchThrottled):
        _service([first, second]).search("dev")


def test_throttled_with_an_expired_cache_entry_serves_it_as_stale() -> None:
    provider = FakeProvider([_posting("1")])
    clock = FakeClock()
    service = _service([provider], clock=clock, ttl=60.0)
    service.search("dev")

    provider.error = JobSearchThrottled("429")
    clock.advance(3600.0)
    result = service.search("dev")

    assert result.stale is True
    assert result.cached is True
    assert [p.id for p in result.postings] == ["1"]
    assert len(provider.queries) == 2


def test_stale_fallback_is_not_used_when_no_entry_exists() -> None:
    provider = FakeProvider(error=JobSearchThrottled("429"))
    with pytest.raises(JobSearchThrottled):
        _service([provider]).search("dev")


# ---------------------------------------------------------------------------
# Detail.
# ---------------------------------------------------------------------------


def test_get_detail_delegates_to_the_first_provider_that_has_it() -> None:
    empty = FakeProvider([], name="a")
    holder = FakeProvider([_posting("1")], name="b")
    detail = _service([empty, holder]).get_detail("1")

    assert detail is not None
    assert detail.id == "1"
    assert empty.detail_ids == ["1"]
    assert holder.detail_ids == ["1"]


def test_get_detail_returns_none_when_no_provider_has_it() -> None:
    assert _service([FakeProvider([])]).get_detail("404") is None


def test_get_detail_skips_a_throttled_provider() -> None:
    failing = FakeProvider(error=JobSearchThrottled("429"), name="a")
    holder = FakeProvider([_posting("1")], name="b")
    detail = _service([failing, holder]).get_detail("1")

    assert detail is not None
    assert detail.id == "1"


def test_get_detail_raises_when_every_provider_fails() -> None:
    provider = FakeProvider(error=JobSearchThrottled("429"))
    with pytest.raises(JobSearchThrottled):
        _service([provider]).get_detail("1")


# ---------------------------------------------------------------------------
# Pre-score and ordering by match.
# ---------------------------------------------------------------------------

CV_TEXT = "Desarrollador con Python, FastAPI y PostgreSQL."


def test_prescores_are_aligned_with_the_postings() -> None:
    provider = FakeProvider(
        [
            _posting("python", title="Python Developer"),
            _posting("ruby", title="Ruby Engineer"),
        ]
    )
    result = _service([provider]).search("dev", cv_text=CV_TEXT)

    assert [p.id for p in result.postings] == ["python", "ruby"]
    # The scale belongs to the pre-score, not to this service: what the
    # service guarantees is the order and the alignment.
    assert result.prescores[0].score > result.prescores[1].score
    assert result.prescores[0].matched_keywords == ("python",)


def test_no_prescores_without_cv_text() -> None:
    result = _service([FakeProvider([_posting("1")])]).search("dev")

    assert result.prescores == ()


def test_the_prescore_uses_the_criteria_of_the_posting() -> None:
    """The criteria the board published feed the criteria component of
    the pre-score."""
    provider = FakeProvider(
        [_posting("1", title="Desarrollador Backend", criteria={"Nivel de experiencia": "Senior"})]
    )
    result = _service([provider]).search("dev", cv_text="Desarrollador junior con Python")

    prescore = result.prescores[0]
    component = next(
        item for item in prescore.components if item.name == "criteria_match"
    )
    assert component.value == 0.0


def test_the_prescore_reads_the_description_the_listing_carries() -> None:
    """BuscoTrabajo and Get on Board publish the description in the
    listing: the requirements of the posting are then really known."""
    provider = FakeProvider(
        [
            _posting(
                "1",
                title="Desarrollador Backend",
                description="Buscamos alguien con Laravel y PHP.",
            )
        ]
    )
    result = _service([provider]).search("dev", cv_text=CV_TEXT)

    prescore = result.prescores[0]
    assert prescore.matched_keywords == ()
    assert prescore.missing_keywords == ("laravel", "php")


def test_a_posting_without_criteria_has_no_criteria_component() -> None:
    provider = FakeProvider([_posting("1", title="Desarrollador Backend")])
    result = _service([provider]).search("dev", cv_text="Desarrollador junior con Python")

    prescore = result.prescores[0]
    component = next(
        item for item in prescore.components if item.name == "criteria_match"
    )
    assert component.value is None
    assert component.weight == 0.0


def test_sort_by_match_orders_by_score_descending() -> None:
    provider = FakeProvider(
        [
            _posting("ruby", title="Ruby Engineer", minutes_ago=5),
            _posting("python", title="Python Developer", minutes_ago=600),
        ]
    )
    result = _service([provider]).search("dev", cv_text=CV_TEXT, sort="match")

    assert [p.id for p in result.postings] == ["python", "ruby"]
    assert result.prescores[0].score > result.prescores[1].score


def test_sort_by_match_breaks_ties_by_recency() -> None:
    provider = FakeProvider(
        [
            _posting("old", title="Python Developer", minutes_ago=600),
            _posting("new", title="Python Developer", minutes_ago=5),
        ]
    )
    result = _service([provider]).search("dev", cv_text=CV_TEXT, sort="match")

    assert [p.id for p in result.postings] == ["new", "old"]


def test_sort_by_match_requires_cv_text() -> None:
    with pytest.raises(ValueError, match="cv_text"):
        _service([FakeProvider([_posting("1")])]).search("dev", sort="match")


def test_prescores_do_not_bust_the_provider_cache() -> None:
    provider = FakeProvider([_posting("1", title="Python Developer")])
    service = _service([provider])

    service.search("dev", cv_text=CV_TEXT, sort="match")
    service.search("dev", cv_text=CV_TEXT, sort="recent")

    assert len(provider.queries) == 1


def test_unknown_sort_is_rejected() -> None:
    with pytest.raises(ValueError, match="sort"):
        _service([FakeProvider([_posting("1")])]).search("dev", cv_text=CV_TEXT, sort="relevance")


# ---------------------------------------------------------------------------
# Detail cache — the deep match fetches the detail of a posting, and the
# provider throttles hard, so the same posting must not cost a new
# request every time the user asks for its match.
# ---------------------------------------------------------------------------


def test_detail_is_cached_after_the_first_fetch() -> None:
    provider = FakeProvider([_posting("1")])
    service = _service([provider])

    first = service.get_detail("1")
    second = service.get_detail("1")

    assert first is not None
    assert second == first
    assert provider.detail_ids == ["1"]


def test_detail_cache_expires_after_the_ttl() -> None:
    provider = FakeProvider([_posting("1")])
    clock = FakeClock()
    service = _service([provider], clock=clock, ttl=60.0)

    service.get_detail("1")
    clock.advance(61.0)
    service.get_detail("1")

    assert provider.detail_ids == ["1", "1"]


def test_detail_cache_serves_a_stale_entry_while_the_provider_throttles() -> None:
    provider = FakeProvider([_posting("1")])
    clock = FakeClock()
    service = _service([provider], clock=clock, ttl=60.0)
    service.get_detail("1")

    provider.error = JobSearchThrottled("429")
    clock.advance(3600.0)
    detail = service.get_detail("1")

    assert detail is not None
    assert detail.id == "1"


def test_detail_cache_does_not_cache_a_missing_posting() -> None:
    provider = FakeProvider([])
    service = _service([provider])

    assert service.get_detail("404") is None
    assert service.get_detail("404") is None
    assert provider.detail_ids == ["404", "404"]


# ---------------------------------------------------------------------------
# Every source answers a search.
#
# The chain used to stop at the first provider that answered, so the user
# only ever saw the offers of LinkedIn and none of the boards that were
# implemented next to it.
# ---------------------------------------------------------------------------


def test_every_provider_of_the_chain_is_asked() -> None:
    linkedin = FakeProvider([_posting("1")], name="linkedin_guest")
    computrabajo = FakeProvider([_posting("2")], name="computrabajo")
    magneto = FakeProvider([_posting("3")], name="magneto")

    result = _service([linkedin, computrabajo, magneto]).search("dev")

    assert len(linkedin.queries) == 1
    assert len(computrabajo.queries) == 1
    assert len(magneto.queries) == 1
    assert [p.id for p in result.postings] == ["1", "2", "3"]


def test_a_failing_provider_does_not_lose_the_search() -> None:
    failing = FakeProvider(
        error=JobSearchThrottled("LinkedIn throttled the request (HTTP 429)"),
        name="linkedin_guest",
    )
    working = FakeProvider([_posting("2")], name="computrabajo")

    result = _service([failing, working]).search("dev")

    assert [p.id for p in result.postings] == ["2"]
    assert result.source == "computrabajo"
    assert result.failures == (
        ("linkedin_guest", "LinkedIn throttled the request (HTTP 429)"),
    )


def test_the_result_reports_every_source_and_every_failure() -> None:
    linkedin = FakeProvider([_posting("1")], name="linkedin_guest")
    magneto = FakeProvider(
        error=JobSearchError("Magneto request failed: sin red"), name="magneto"
    )
    computrabajo = FakeProvider([_posting("2"), _posting("3")], name="computrabajo")

    result = _service([linkedin, computrabajo, magneto]).search("dev")

    assert result.sources == (("linkedin_guest", 1), ("computrabajo", 2))
    assert result.failures == (("magneto", "Magneto request failed: sin red"),)
    # The source of the compatibility field is the first one that answered.
    assert result.source == "linkedin_guest"


def test_the_merged_list_alternates_between_the_sources() -> None:
    """The list shows the variety of the sources, not thirty cards of the
    first one."""
    first = FakeProvider(
        [_posting("a1"), _posting("a2"), _posting("a3")], name="a"
    )
    second = FakeProvider(
        [_posting("b1"), _posting("b2"), _posting("b3")], name="b"
    )

    result = _service([first, second]).search("dev")

    assert [p.id for p in result.postings] == ["a1", "b1", "a2", "b2", "a3", "b3"]


def test_the_same_posting_of_two_sources_is_reported_once() -> None:
    """BuscoTrabajo publishes the postings of the other boards: the same
    offer arrives twice and must be reported once."""
    first = FakeProvider(
        [_posting("1", url="https://example.test/oferta?utm=source=a")], name="a"
    )
    second = FakeProvider(
        [_posting("2", url="https://example.test/oferta/")], name="b"
    )

    result = _service([first, second]).search("dev")

    assert [p.id for p in result.postings] == ["1"]
    # The first occurrence wins: the chain decides who represents it.
    assert result.postings[0].id == "1"


def test_a_posting_without_a_url_is_deduplicated_by_title_and_company() -> None:
    first = FakeProvider(
        [_posting("1", title="Desarrollador Backend", company="Acme", url="")], name="a"
    )
    second = FakeProvider(
        [_posting("2", title="desarrollador  backend", company="ACME", url="")], name="b"
    )

    result = _service([first, second]).search("dev")

    assert [p.id for p in result.postings] == ["1"]


def test_each_provider_contributes_at_most_the_per_provider_limit() -> None:
    provider = FakeProvider([_posting(str(index)) for index in range(20)], name="a")

    result = _service([provider], per_provider_limit=3).search("dev")

    assert [p.id for p in result.postings] == ["0", "1", "2"]


def test_the_default_per_provider_limit_is_25() -> None:
    """Ten was too short: a common role yields dozens of postings and the
    good matches were cut off at the end of the list."""
    assert DEFAULT_PER_PROVIDER_LIMIT == 25

    provider = FakeProvider([_posting(str(index)) for index in range(40)], name="a")

    result = _service([provider]).search("dev")

    assert len(result.postings) == 25


def test_the_search_can_ask_for_another_per_provider_limit() -> None:
    """The user chooses how many postings per source the list shows."""
    provider = FakeProvider([_posting(str(index)) for index in range(40)], name="a")

    result = _service([provider]).search("dev", per_provider_limit=10)

    assert len(result.postings) == 10


def test_an_invalid_per_provider_limit_is_ignored() -> None:
    """A typo must not empty the list: the limit of the service wins."""
    provider = FakeProvider([_posting(str(index)) for index in range(40)], name="a")

    result = _service([provider], per_provider_limit=5).search("dev", per_provider_limit=0)

    assert len(result.postings) == 5


def test_a_bigger_limit_is_served_from_the_page_that_was_already_paid_for() -> None:
    """The limit is a cap of what the list shows, not of what was paid
    for: asking for more postings must not cost another request."""
    provider = FakeProvider([_posting(str(index)) for index in range(30)], name="a")
    service = _service([provider], per_provider_limit=10)

    first = service.search("dev")
    second = service.search("dev", per_provider_limit=30)

    assert len(first.postings) == 10
    assert len(second.postings) == 30
    assert len(provider.queries) == 1


def test_the_per_provider_limit_comes_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("JOB_SEARCH_PER_PROVIDER_LIMIT", "4")
    provider = FakeProvider([_posting(str(index)) for index in range(10)], name="a")
    service = JobSearchService([provider], clock=FakeClock(), now=lambda: NOW)

    result = service.search("dev")

    assert len(result.postings) == 4


# ---------------------------------------------------------------------------
# The cache of the providers: a search that was already paid for costs
# nothing.
# ---------------------------------------------------------------------------


def test_the_second_identical_search_issues_no_request() -> None:
    provider = FakeProvider([_posting("1")], name="a")
    service = _service([provider])

    service.search("dev")
    second = service.search("dev")

    assert len(provider.queries) == 1
    assert second.cached is True


def test_a_provider_with_its_own_ttl_keeps_its_page_longer() -> None:
    """SerpApi and BuscoTrabajo keep their page half an hour: the global
    TTL of the service does not shorten it."""
    provider = FakeProvider([_posting("1")], name="paid")
    provider.cache_ttl_seconds = 1800
    clock = FakeClock()
    service = _service([provider], clock=clock, ttl=60.0)

    service.search("dev")
    clock.advance(61.0)
    service.search("dev")

    assert len(provider.queries) == 1


def test_the_page_of_a_provider_expires_after_its_own_ttl() -> None:
    provider = FakeProvider([_posting("1")], name="paid")
    provider.cache_ttl_seconds = 1800
    clock = FakeClock()
    service = _service([provider], clock=clock, ttl=60.0)

    service.search("dev")
    clock.advance(1801.0)
    service.search("dev")

    assert len(provider.queries) == 2


# ---------------------------------------------------------------------------
# The hourly budget of a provider: a paid quota cannot be burned by
# accident.
# ---------------------------------------------------------------------------


def test_the_hourly_budget_skips_the_provider_and_reports_it() -> None:
    paid = FakeProvider([_posting("1")], name="paid")
    paid.max_searches_per_hour = 1
    free = FakeProvider([_posting("2")], name="free")
    clock = FakeClock()
    service = _service([paid, free], clock=clock, ttl=60.0)

    service.search("dev")
    clock.advance(61.0)  # the pages expire
    result = service.search("dev")

    # The provider over its budget is not asked: nothing is spent.
    assert len(paid.queries) == 1
    assert len(free.queries) == 2
    assert result.failures == (("paid", "hourly budget exhausted (1 per hour)"),)
    assert [p.id for p in result.postings] == ["2"]


def test_a_provider_served_from_the_cache_does_not_consume_the_budget() -> None:
    provider = FakeProvider([_posting("1")], name="paid")
    provider.max_searches_per_hour = 1
    service = _service([provider])

    service.search("dev")
    second = service.search("dev")

    assert len(provider.queries) == 1
    assert second.failures == ()
    assert second.cached is True


def test_the_budget_of_a_provider_is_emptied_after_an_hour() -> None:
    provider = FakeProvider([_posting("1")], name="paid")
    provider.max_searches_per_hour = 1
    clock = FakeClock()
    service = _service([provider], clock=clock, ttl=60.0)

    service.search("dev")
    clock.advance(61.0)
    service.search("dev")
    # The budget of the hour is spent: the provider is not asked again.
    assert len(provider.queries) == 1

    clock.advance(3601.0)
    service.search("dev")

    # The hour is over: the budget is empty again.
    assert len(provider.queries) == 2


# ---------------------------------------------------------------------------
# The accumulation: "Cargar más" asks for more, it does not start over.
# ---------------------------------------------------------------------------


def test_load_more_accumulates_the_pages_of_the_providers() -> None:
    provider = PagingProvider()
    service = _service([provider])

    first = service.search("dev")
    second = service.search("dev", start=2)
    third = service.search("dev", start=4)

    assert [p.id for p in first.postings] == ["0", "1"]
    assert [p.id for p in second.postings] == ["0", "1", "2", "3"]
    assert [p.id for p in third.postings] == ["0", "1", "2", "3", "4", "5"]
    # Every provider continues from the offset it reached.
    assert [query.start for query in provider.queries] == [0, 2, 4]


def test_a_fresh_search_resets_the_accumulation() -> None:
    provider = PagingProvider()
    provider.cache_ttl_seconds = 0
    service = _service([provider])

    service.search("dev")
    service.search("dev", start=2)
    fresh = service.search("dev")

    assert [p.id for p in fresh.postings] == ["0", "1"]
    # The fresh search asks every provider for its first page again.
    assert provider.queries[-1].start == 0


def test_a_provider_that_answers_with_nothing_stops_contributing() -> None:
    empty = FakeProvider([], name="empty")
    empty.cache_ttl_seconds = 0
    working = FakeProvider([_posting("2")], name="working")
    service = _service([empty, working])

    result = service.search("dev")
    assert result.sources == (("empty", 0), ("working", 1))

    more = service.search("dev", start=1)
    # The empty provider stays at its offset: it has nothing to offer.
    assert [query.start for query in empty.queries] == [0, 0]
    assert [p.id for p in more.postings] == ["2"]


# ---------------------------------------------------------------------------
# The detail of a posting.
#
# The description of a posting is where its requirements live, and the
# listing of a board usually does not publish it: a posting whose
# requirements could not be read is scored from its title alone and
# looks like a bad match when it is a perfect one. The detail is the
# scarce resource of a provider though (LinkedIn answers 429 on the
# third detail call), so every provider declares how many details it
# tolerates per search and the service never asks for more.
# ---------------------------------------------------------------------------


def test_a_search_with_a_cv_enriches_at_most_the_budget_of_the_provider() -> None:
    provider = DetailProvider([_posting(str(index)) for index in range(10)])
    provider.detail_fetch_budget = 3

    result = _service([provider]).search("dev", cv_text=CV_TEXT)

    assert len(provider.detail_ids) == 3
    # The list is complete: the enrichment never hides a posting.
    assert len(result.postings) == 10


def test_a_provider_without_a_detail_budget_is_never_asked_for_a_detail() -> None:
    provider = DetailProvider([_posting("1")])
    provider.detail_fetch_budget = 0

    _service([provider]).search("dev", cv_text=CV_TEXT)

    assert provider.detail_ids == []


def test_a_search_without_a_cv_asks_for_no_detail() -> None:
    """There is nothing to score: no detail is worth a request."""
    provider = DetailProvider([_posting("1")])
    provider.detail_fetch_budget = 5

    _service([provider]).search("dev")

    assert provider.detail_ids == []


def test_the_enrichment_picks_the_postings_with_the_best_cheap_score_first() -> None:
    """The budget goes to the postings that look closest to the CV."""
    provider = DetailProvider(
        [
            _posting("ruby", title="Ruby on Rails Engineer"),
            _posting("javascript", title="JavaScript Developer"),
            _posting("python", title="Python Developer"),
        ]
    )
    provider.detail_fetch_budget = 1

    _service([provider]).search("dev", cv_text=CV_TEXT)

    assert provider.detail_ids == ["python"]


def test_a_posting_whose_cheap_score_is_zero_is_the_last_candidate() -> None:
    provider = DetailProvider(
        [
            _posting("contador", title="Contador"),
            _posting("javascript", title="JavaScript Developer"),
            _posting("python", title="Python Developer"),
        ]
    )
    provider.detail_fetch_budget = 2

    _service([provider]).search("dev", cv_text=CV_TEXT)

    # The two postings that look like the CV are asked for first; the
    # one that does not look like it at all is the last candidate.
    assert provider.detail_ids == ["python", "javascript"]


def test_a_failing_detail_does_not_lose_the_search_and_is_reported() -> None:
    provider = DetailProvider(
        [_posting("1", title="Python Developer")],
        name="computrabajo",
        detail_error=JobSearchThrottled("Computrabajo throttled the request (HTTP 429)."),
    )
    provider.detail_fetch_budget = 1

    result = _service([provider]).search("dev", cv_text=CV_TEXT)

    # The search is not lost: the posting keeps its title-only score.
    assert [p.id for p in result.postings] == ["1"]
    assert result.prescores[0] is not None
    assert result.scored_with_description == frozenset()
    assert result.failures == (
        ("computrabajo", "Computrabajo throttled the request (HTTP 429)."),
    )


def test_the_total_detail_requests_of_a_search_are_bounded_by_the_budgets() -> None:
    first = DetailProvider([_posting(str(index)) for index in range(30)], name="a")
    first.detail_fetch_budget = 12
    second = DetailProvider([_posting(f"b{index}") for index in range(30)], name="b")
    second.detail_fetch_budget = 0

    _service([first, second]).search("dev", cv_text=CV_TEXT)

    # Twelve today: only Computrabajo can afford a detail.
    assert len(first.detail_ids) == 12
    assert len(second.detail_ids) == 0
    assert len(first.detail_ids) + len(second.detail_ids) == 12


def test_the_score_of_an_enriched_posting_uses_the_description() -> None:
    """The requirements of the posting live in its description: the
    score of an enriched posting knows them."""
    provider = DetailProvider([_posting("1", title="Desarrollador Backend")])
    provider.detail_fetch_budget = 1
    provider.details["1"] = _posting(
        "1", title="Desarrollador Backend", description="Buscamos alguien con Laravel y PHP."
    )

    result = _service([provider]).search("dev", cv_text=CV_TEXT)

    prescore = result.prescores[0]
    assert prescore.missing_keywords == ("laravel", "php")


def test_the_result_says_which_postings_were_scored_with_the_description() -> None:
    provider = DetailProvider([_posting("1", title="Desarrollador Backend")])
    provider.detail_fetch_budget = 1
    provider.details["1"] = _posting(
        "1", title="Desarrollador Backend", description="Buscamos alguien con Laravel y PHP."
    )

    result = _service([provider]).search("dev", cv_text=CV_TEXT)

    assert result.scored_with_description == frozenset({"1"})


def test_a_posting_scored_with_its_title_alone_is_not_in_the_set() -> None:
    """The card must say that the estimate saw no description: it may
    understate the match."""
    provider = DetailProvider([_posting("1", title="Desarrollador Backend")])
    provider.detail_fetch_budget = 0

    result = _service([provider]).search("dev", cv_text=CV_TEXT)

    assert result.scored_with_description == frozenset()


def test_a_posting_whose_listing_carries_a_description_is_scored_with_it() -> None:
    """BuscoTrabajo and Get on Board publish the description in the
    listing: their score was measured with it."""
    provider = DetailProvider(
        [_posting("1", title="Desarrollador Backend", description="Laravel y PHP.")]
    )

    result = _service([provider]).search("dev", cv_text=CV_TEXT)

    assert result.scored_with_description == frozenset({"1"})


def test_the_detail_of_the_enrichment_is_cached_for_the_posting_opened_later() -> None:
    """Opening a posting afterwards must cost nothing: the detail was
    already paid for during the search."""
    provider = DetailProvider([_posting("1")])
    provider.detail_fetch_budget = 1
    provider.details["1"] = _posting("1", description="Buscamos alguien con Laravel y PHP.")

    service = _service([provider])
    service.search("dev", cv_text=CV_TEXT)
    detail = service.get_detail("1")

    assert detail is not None
    assert detail.description == "Buscamos alguien con Laravel y PHP."
    assert provider.detail_ids == ["1"]


def test_a_provider_over_its_hourly_budget_is_not_asked_for_a_detail() -> None:
    provider = DetailProvider([_posting("1")])
    provider.detail_fetch_budget = 5
    provider.max_searches_per_hour = 1

    _service([provider]).search("dev", cv_text=CV_TEXT)

    # The provider spent its one search of the hour: it is not asked
    # for a detail either.
    assert provider.detail_ids == []


def test_a_provider_with_budget_left_is_asked_for_its_details() -> None:
    provider = DetailProvider([_posting("1")])
    provider.detail_fetch_budget = 5
    provider.max_searches_per_hour = 10

    _service([provider]).search("dev", cv_text=CV_TEXT)

    assert provider.detail_ids == ["1"]


def test_the_detail_of_a_provider_is_not_asked_twice_in_the_same_search() -> None:
    """The same posting must not cost two requests: the detail is read
    from the cache of the service."""
    provider = DetailProvider([_posting("1")])
    provider.detail_fetch_budget = 5
    provider.details["1"] = _posting("1", description="Laravel y PHP.")

    service = _service([provider])
    service.search("dev", cv_text=CV_TEXT)
    service.search("dev", cv_text=CV_TEXT)

    assert provider.detail_ids == ["1"]


def test_the_real_providers_declare_their_detail_budget() -> None:
    """Only Computrabajo can afford a detail: its listing is fast and
    it does not throttle."""
    from adapters.jobs.buscotrabajo_provider import BuscoTrabajoJobProvider
    from adapters.jobs.computrabajo_provider import ComputrabajoJobProvider
    from adapters.jobs.getonboard_provider import GetOnBoardJobProvider
    from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider
    from adapters.jobs.magneto_provider import MagnetoJobProvider
    from adapters.jobs.serpapi_provider import SerpApiJobProvider

    assert ComputrabajoJobProvider.detail_fetch_budget == 12
    assert LinkedInGuestJobProvider.detail_fetch_budget == 0
    assert MagnetoJobProvider.detail_fetch_budget == 0
    assert GetOnBoardJobProvider.detail_fetch_budget == 0
    assert BuscoTrabajoJobProvider.detail_fetch_budget == 0
    assert SerpApiJobProvider.detail_fetch_budget == 0
