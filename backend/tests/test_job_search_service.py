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

from application.services.job_search_service import JobSearchService
from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled

NOW = datetime(2026, 12, 4, 12, 0, 0)


def _posting(
    job_id: str,
    *,
    title: str = "Senior Python Developer",
    location: str = "Cali, Valle del Cauca",
    minutes_ago: int | None = 60,
    description: str | None = None,
    criteria: dict[str, str] | None = None,
) -> JobPosting:
    return JobPosting(
        id=job_id,
        title=title,
        company="Acme",
        location=location,
        url=f"https://example.test/{job_id}",
        source="fake",
        age_text=None if minutes_ago is None else f"Hace {minutes_ago} minutos",
        posted_at=None if minutes_ago is None else NOW - timedelta(minutes=minutes_ago),
        description=description,
        criteria=criteria or {},
    )


class FakeProvider:
    provider_name = "fake"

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


class FakeClock:
    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def _service(providers, clock: FakeClock | None = None, ttl: float = 300.0) -> JobSearchService:
    return JobSearchService(
        providers,
        cache_ttl_seconds=ttl,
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
