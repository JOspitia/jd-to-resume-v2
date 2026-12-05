"""
Tests for the alerts service: which saved searches are polled, how
often, and what counts as a new posting.

Two rules are the heart of the feature:

  * the polling floor — a search polled a moment ago is skipped, so the
    provider is never hit more often than the floor (it limits per IP
    and the polling is what drains that budget fastest);
  * a posting is new only once — the second poll of the same search
    finds nothing new.

The search service and the clock are injected: no network, no waiting.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, ".")

from application.services.job_alert_service import JobAlertService
from application.services.job_search_service import JobSearchResult
from application.services.saved_search_store import SavedSearchStore
from domain.job_posting import JobPosting, JobSearchError
from domain.job_saved_search import (
    JobAlertsDisabled,
    PollFloorNotElapsed,
    SavedSearchNotFound,
)


NOW = datetime(2026, 12, 4, 10, 0, 0)
HOUR = 3600


class FakeClock:
    """A clock the test moves by hand: no sleeping, no flakiness."""

    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


class FakeSearchService:
    """Stands in for the real search service: it never touches the net."""

    def __init__(self, postings=None, error: Exception | None = None) -> None:
        self.postings = list(postings or [])
        self.error = error
        self.calls: list[dict] = []

    def search(self, keywords, **kwargs):
        self.calls.append({"keywords": keywords, **kwargs})
        if self.error is not None:
            raise self.error
        return JobSearchResult(
            postings=list(self.postings), source="fake", cached=False, stale=False
        )


def _posting(job_id: str = "1", **overrides) -> JobPosting:
    fields = {
        "id": job_id,
        "title": "Senior Python Developer",
        "company": "Acme",
        "location": "Cali, Valle del Cauca",
        "url": f"https://example.test/{job_id}",
        "source": "linkedin_guest",
        "age_text": "Hace 1 hora",
    }
    fields.update(overrides)
    return JobPosting(**fields)


@pytest.fixture
def db_path(tmp_path) -> str:
    return str(tmp_path / "jobs.sqlite3")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def store(db_path, clock) -> SavedSearchStore:
    store = SavedSearchStore(db_path, now=clock)
    yield store
    store.close()


@pytest.fixture
def search_service() -> FakeSearchService:
    return FakeSearchService()


@pytest.fixture
def alerts(store, search_service, clock) -> JobAlertService:
    return JobAlertService(
        store=store,
        search_service=search_service,
        poll_interval_seconds=HOUR,
        now=clock,
    )


# ---------------------------------------------------------------------------
# The first poll
# ---------------------------------------------------------------------------


def test_the_first_poll_returns_every_posting_as_new(alerts, search_service) -> None:
    search_service.postings = [_posting("1"), _posting("2")]
    saved = alerts.store.create(name="Uno", keywords="dev")

    result = alerts.poll(saved.id)

    assert result.count == 2
    assert result.polled is True
    assert [posting.id for posting in result.new_postings] == ["1", "2"]
    assert result.new_postings[0].title == "Senior Python Developer"
    assert result.new_postings[0].company == "Acme"
    assert result.new_postings[0].location == "Cali, Valle del Cauca"
    assert result.new_postings[0].age_text == "Hace 1 hora"
    assert result.new_postings[0].url == "https://example.test/1"


def test_the_poll_forwards_the_filters_of_the_saved_search(alerts, search_service) -> None:
    saved = alerts.store.create(
        name="Uno",
        keywords="desarrollador de software",
        location="Cali, Valle del Cauca",
        freshness_seconds=3600,
        language="en",
        modality="remote",
    )

    alerts.poll(saved.id)

    assert search_service.calls == [
        {
            "keywords": "desarrollador de software",
            "location": "Cali, Valle del Cauca",
            "freshness_seconds": 3600,
            "language": "en",
            "modality": "remote",
        }
    ]


def test_polling_an_unknown_saved_search_raises(alerts) -> None:
    with pytest.raises(SavedSearchNotFound):
        alerts.poll("no-existe")


# ---------------------------------------------------------------------------
# A posting is new only once.
# ---------------------------------------------------------------------------


def test_a_second_poll_of_the_same_search_returns_no_new_postings(
    alerts, search_service, clock
) -> None:
    search_service.postings = [_posting("1")]
    saved = alerts.store.create(name="Uno", keywords="dev")
    alerts.poll(saved.id)

    clock.advance(2 * HOUR)
    result = alerts.poll(saved.id)

    assert result.count == 0
    assert list(result.new_postings) == []


def test_a_new_posting_appears_only_once(alerts, search_service, clock) -> None:
    search_service.postings = [_posting("1")]
    saved = alerts.store.create(name="Uno", keywords="dev")
    alerts.poll(saved.id)

    search_service.postings = [_posting("1"), _posting("2")]
    clock.advance(2 * HOUR)
    result = alerts.poll(saved.id)

    assert [posting.id for posting in result.new_postings] == ["2"]


def test_the_postings_found_by_the_last_poll_are_listed_without_polling_again(
    alerts, search_service
) -> None:
    search_service.postings = [_posting("1"), _posting("2")]
    saved = alerts.store.create(name="Uno", keywords="dev")
    alerts.poll(saved.id)

    listed = alerts.list_new(saved.id)

    assert [posting.id for posting in listed] == ["1", "2"]
    # Listing is not a poll: the provider was not asked again.
    assert len(search_service.calls) == 1


def test_list_new_of_a_search_that_was_never_polled_is_empty(alerts) -> None:
    saved = alerts.store.create(name="Uno", keywords="dev")

    assert alerts.list_new(saved.id) == []


def test_the_new_count_of_a_search_is_the_number_of_postings_of_the_last_poll(
    alerts, search_service
) -> None:
    search_service.postings = [_posting("1"), _posting("2")]
    saved = alerts.store.create(name="Uno", keywords="dev")

    assert alerts.new_count(saved.id) == 0

    alerts.poll(saved.id)

    assert alerts.new_count(saved.id) == 2


# ---------------------------------------------------------------------------
# The polling floor.
# ---------------------------------------------------------------------------


def test_a_search_polled_before_the_floor_is_skipped(alerts, search_service) -> None:
    search_service.postings = [_posting("1")]
    saved = alerts.store.create(name="Uno", keywords="dev")
    alerts.poll(saved.id)

    with pytest.raises(PollFloorNotElapsed):
        alerts.poll(saved.id)

    # The provider was asked exactly once.
    assert len(search_service.calls) == 1


def test_the_skipped_poll_says_when_it_can_run_again(alerts, search_service, clock) -> None:
    search_service.postings = [_posting("1")]
    saved = alerts.store.create(name="Uno", keywords="dev")
    alerts.poll(saved.id)
    clock.advance(600)

    with pytest.raises(PollFloorNotElapsed) as excinfo:
        alerts.poll(saved.id)

    assert excinfo.value.next_poll_at == NOW + timedelta(seconds=HOUR)
    assert "2026-12-04T11:00:00" in str(excinfo.value)


def test_the_search_runs_again_once_the_floor_has_elapsed(
    alerts, search_service, clock
) -> None:
    search_service.postings = [_posting("1")]
    saved = alerts.store.create(name="Uno", keywords="dev")
    alerts.poll(saved.id)
    clock.advance(HOUR)

    result = alerts.poll(saved.id)

    assert result.polled is True
    assert len(search_service.calls) == 2


def test_the_floor_is_respected_across_a_restart(db_path, clock, search_service) -> None:
    first_store = SavedSearchStore(db_path, now=clock)
    first_alerts = JobAlertService(
        store=first_store,
        search_service=search_service,
        poll_interval_seconds=HOUR,
        now=clock,
    )
    saved = first_store.create(name="Uno", keywords="dev")
    first_alerts.poll(saved.id)
    first_store.close()

    # The backend restarts: a brand new store and service, same file.
    second_store = SavedSearchStore(db_path, now=clock)
    second_alerts = JobAlertService(
        store=second_store,
        search_service=search_service,
        poll_interval_seconds=HOUR,
        now=clock,
    )
    try:
        assert second_store.get(saved.id).last_polled_at == NOW
        with pytest.raises(PollFloorNotElapsed):
            second_alerts.poll(saved.id)
        assert len(search_service.calls) == 1
    finally:
        second_store.close()


def test_a_failed_search_consumes_the_floor(alerts, search_service) -> None:
    """A provider that refuses must not be asked again right away."""
    saved = alerts.store.create(name="Uno", keywords="dev")
    search_service.error = JobSearchError("LinkedIn request failed: sin red")

    with pytest.raises(JobSearchError):
        alerts.poll(saved.id)

    search_service.error = None
    with pytest.raises(PollFloorNotElapsed):
        alerts.poll(saved.id)


def test_poll_all_polls_every_search_with_the_alerts_on(alerts, search_service) -> None:
    search_service.postings = [_posting("1")]
    alerts.store.create(name="Uno", keywords="dev")
    alerts.store.create(name="Dos", keywords="qa")

    results = alerts.poll_all()

    assert [result.saved_search_id for result in results] == [
        saved.id for saved in alerts.store.list()
    ]
    assert all(result.polled for result in results)
    assert len(search_service.calls) == 2


def test_poll_all_leaves_out_the_searches_with_the_alerts_off(alerts, search_service) -> None:
    alerts.store.create(name="Uno", keywords="dev")
    alerts.store.create(name="Dos", keywords="qa", alerts_enabled=False)

    results = alerts.poll_all()

    assert len(results) == 1
    assert len(search_service.calls) == 1


def test_poll_all_reports_the_searches_it_had_to_skip(alerts, search_service) -> None:
    saved = alerts.store.create(name="Uno", keywords="dev")
    alerts.poll(saved.id)
    search_service.calls.clear()

    results = alerts.poll_all()

    assert len(results) == 1
    assert results[0].polled is False
    assert results[0].count == 0
    assert results[0].next_poll_at == NOW + timedelta(seconds=HOUR)
    assert search_service.calls == []


def test_poll_all_does_nothing_when_the_alerts_are_switched_off(
    store, search_service, clock
) -> None:
    alerts = JobAlertService(
        store=store,
        search_service=search_service,
        poll_interval_seconds=HOUR,
        now=clock,
        enabled=False,
    )
    store.create(name="Uno", keywords="dev")

    assert alerts.poll_all() == []
    assert search_service.calls == []


def test_polling_a_search_with_the_alerts_switched_off_raises(store, search_service, clock) -> None:
    alerts = JobAlertService(
        store=store,
        search_service=search_service,
        poll_interval_seconds=HOUR,
        now=clock,
        enabled=False,
    )
    saved = store.create(name="Uno", keywords="dev")

    with pytest.raises(JobAlertsDisabled):
        alerts.poll(saved.id)
