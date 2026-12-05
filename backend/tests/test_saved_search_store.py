"""
Tests for the SQLite store of the saved searches.

The store is the only piece of the saved-searches feature that survives
a restart of the backend, so these tests pin what has to survive: the
searches themselves, the postings already seen and the moment of the
last poll (the floor of the polling frequency is computed from it).

No network, no clock of its own: the clock is injected and the
database lives in a temporary file outside the repository.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, ".")

from application.services.saved_search_store import SavedSearchStore
from domain.job_saved_search import SavedSearchNotFound


CREATED_AT = datetime(2026, 12, 4, 10, 0, 0)


@pytest.fixture
def db_path(tmp_path) -> str:
    """A SQLite file in the system temp dir: never inside the repo."""
    return str(tmp_path / "jobs.sqlite3")


@pytest.fixture
def store(db_path):
    store = SavedSearchStore(db_path, now=lambda: CREATED_AT)
    yield store
    store.close()


# ---------------------------------------------------------------------------
# create / list / get
# ---------------------------------------------------------------------------


def test_create_stores_the_search_and_its_defaults(store: SavedSearchStore) -> None:
    saved = store.create(name="Backend Python", keywords="desarrollador de software")

    assert saved.id
    assert saved.name == "Backend Python"
    assert saved.keywords == "desarrollador de software"
    assert saved.location is None
    assert saved.freshness_seconds is None
    assert saved.language == "any"
    assert saved.modality == "any"
    assert saved.cv_id is None
    assert saved.alerts_enabled is True
    assert saved.created_at == CREATED_AT
    assert saved.last_polled_at is None


def test_create_keeps_every_filter_it_is_given(store: SavedSearchStore) -> None:
    saved = store.create(
        name="Remoto en inglés",
        keywords="python developer",
        location="Cali, Valle del Cauca",
        freshness_seconds=3600,
        language="en",
        modality="remote",
        cv_id="cv-1",
        alerts_enabled=False,
    )

    assert saved.location == "Cali, Valle del Cauca"
    assert saved.freshness_seconds == 3600
    assert saved.language == "en"
    assert saved.modality == "remote"
    assert saved.cv_id == "cv-1"
    assert saved.alerts_enabled is False


@pytest.mark.parametrize(
    "name,keywords",
    [("", "dev"), ("   ", "dev"), ("Backend", ""), ("Backend", "  \t ")],
)
def test_create_rejects_a_blank_name_or_keywords(
    store: SavedSearchStore, name: str, keywords: str
) -> None:
    with pytest.raises(ValueError):
        store.create(name=name, keywords=keywords)


def test_list_returns_every_saved_search(store: SavedSearchStore) -> None:
    store.create(name="Uno", keywords="dev")
    store.create(name="Dos", keywords="qa")

    listed = store.list()

    assert [saved.name for saved in listed] == ["Uno", "Dos"]


def test_list_is_empty_when_there_is_nothing_saved(store: SavedSearchStore) -> None:
    assert store.list() == []


def test_get_returns_the_saved_search(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")

    found = store.get(saved.id)

    assert found is not None
    assert found.name == "Uno"


def test_get_returns_none_for_an_unknown_id(store: SavedSearchStore) -> None:
    assert store.get("no-existe") is None


# ---------------------------------------------------------------------------
# The store survives a restart of the backend.
# ---------------------------------------------------------------------------


def test_a_saved_search_survives_a_store_reopen(db_path: str) -> None:
    first = SavedSearchStore(db_path, now=lambda: CREATED_AT)
    saved = first.create(name="Backend Python", keywords="dev", location="Cali")
    first.close()

    second = SavedSearchStore(db_path, now=lambda: CREATED_AT)
    try:
        listed = second.list()
        assert len(listed) == 1
        assert listed[0].id == saved.id
        assert listed[0].name == "Backend Python"
        assert listed[0].location == "Cali"
        assert listed[0].created_at == CREATED_AT
    finally:
        second.close()


def test_the_last_poll_is_persisted_across_a_reopen(db_path: str) -> None:
    first = SavedSearchStore(db_path, now=lambda: CREATED_AT)
    saved = first.create(name="Uno", keywords="dev")
    polled_at = CREATED_AT + timedelta(minutes=5)
    first.touch_polled(saved.id, polled_at)
    first.close()

    second = SavedSearchStore(db_path, now=lambda: CREATED_AT)
    try:
        found = second.get(saved.id)
        assert found is not None
        assert found.last_polled_at == polled_at
    finally:
        second.close()


def test_the_seen_postings_survive_a_store_reopen(db_path: str) -> None:
    first = SavedSearchStore(db_path, now=lambda: CREATED_AT)
    saved = first.create(name="Uno", keywords="dev")
    first.mark_seen(saved.id, "job-1", first_seen_at=CREATED_AT, title="Dev", company="Acme")
    first.close()

    second = SavedSearchStore(db_path, now=lambda: CREATED_AT)
    try:
        seen = second.list_seen(saved.id)
        assert len(seen) == 1
        assert seen[0].posting_id == "job-1"
        assert seen[0].title == "Dev"
        assert seen[0].company == "Acme"
        assert seen[0].first_seen_at == CREATED_AT
    finally:
        second.close()


# ---------------------------------------------------------------------------
# delete / rename / set the CV
# ---------------------------------------------------------------------------


def test_delete_removes_the_saved_search(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")

    assert store.delete(saved.id) is True
    assert store.get(saved.id) is None
    assert store.list() == []


def test_delete_of_an_unknown_search_returns_false(store: SavedSearchStore) -> None:
    assert store.delete("no-existe") is False


def test_delete_removes_the_seen_postings_of_the_search(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")
    store.mark_seen(saved.id, "job-1", first_seen_at=CREATED_AT)
    store.mark_seen(saved.id, "job-2", first_seen_at=CREATED_AT)

    store.delete(saved.id)

    assert store.list_seen(saved.id) == []


def test_rename_changes_the_name(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")

    renamed = store.rename(saved.id, "Backend Python")

    assert renamed.name == "Backend Python"
    assert store.get(saved.id).name == "Backend Python"


def test_rename_of_an_unknown_search_raises(store: SavedSearchStore) -> None:
    with pytest.raises(SavedSearchNotFound):
        store.rename("no-existe", "Otro")


def test_rename_rejects_a_blank_name(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")

    with pytest.raises(ValueError):
        store.rename(saved.id, "   ")


def test_set_cv_stores_the_reference_to_the_uploaded_cv(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")

    updated = store.set_cv(saved.id, "cv-42")

    assert updated.cv_id == "cv-42"
    assert store.get(saved.id).cv_id == "cv-42"


def test_set_cv_can_clear_the_reference(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev", cv_id="cv-42")

    updated = store.set_cv(saved.id, None)

    assert updated.cv_id is None


def test_set_cv_of_an_unknown_search_raises(store: SavedSearchStore) -> None:
    with pytest.raises(SavedSearchNotFound):
        store.set_cv("no-existe", "cv-1")


def test_set_alerts_enabled_turns_the_alerts_on_and_off(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev", alerts_enabled=True)

    assert store.set_alerts_enabled(saved.id, False).alerts_enabled is False
    assert store.set_alerts_enabled(saved.id, True).alerts_enabled is True


# ---------------------------------------------------------------------------
# The seen postings
# ---------------------------------------------------------------------------


def test_mark_seen_reports_whether_the_posting_is_new(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")

    assert store.mark_seen(saved.id, "job-1", first_seen_at=CREATED_AT) is True
    assert store.mark_seen(saved.id, "job-1", first_seen_at=CREATED_AT) is False


def test_list_seen_returns_the_postings_of_the_saved_search(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")
    store.mark_seen(
        saved.id,
        "job-1",
        first_seen_at=CREATED_AT,
        title="Senior Python",
        company="Acme",
        location="Cali",
        age_text="Hace 1 hora",
        url="https://example.test/1",
    )

    seen = store.list_seen(saved.id)

    assert len(seen) == 1
    posting = seen[0]
    assert posting.saved_search_id == saved.id
    assert posting.posting_id == "job-1"
    assert posting.first_seen_at == CREATED_AT
    assert posting.title == "Senior Python"
    assert posting.company == "Acme"
    assert posting.location == "Cali"
    assert posting.age_text == "Hace 1 hora"
    assert posting.url == "https://example.test/1"


def test_the_seen_postings_of_one_search_do_not_leak_into_another(
    store: SavedSearchStore,
) -> None:
    first = store.create(name="Uno", keywords="dev")
    second = store.create(name="Dos", keywords="qa")
    store.mark_seen(first.id, "job-1", first_seen_at=CREATED_AT)

    assert store.list_seen(second.id) == []
    assert len(store.list_seen(first.id)) == 1


def test_mark_seen_keeps_the_first_moment_the_posting_was_seen(
    store: SavedSearchStore,
) -> None:
    saved = store.create(name="Uno", keywords="dev")
    later = CREATED_AT + timedelta(hours=2)

    store.mark_seen(saved.id, "job-1", first_seen_at=CREATED_AT)
    store.mark_seen(saved.id, "job-1", first_seen_at=later)

    assert store.list_seen(saved.id)[0].first_seen_at == CREATED_AT


def test_touch_polled_records_the_moment_of_the_poll(store: SavedSearchStore) -> None:
    saved = store.create(name="Uno", keywords="dev")
    polled_at = CREATED_AT + timedelta(minutes=30)

    store.touch_polled(saved.id, polled_at)

    assert store.get(saved.id).last_polled_at == polled_at


def test_touch_polled_of_an_unknown_search_raises(store: SavedSearchStore) -> None:
    with pytest.raises(SavedSearchNotFound):
        store.touch_polled("no-existe", CREATED_AT)


def test_close_is_idempotent(db_path: str) -> None:
    store = SavedSearchStore(db_path, now=lambda: CREATED_AT)
    store.close()
    store.close()
