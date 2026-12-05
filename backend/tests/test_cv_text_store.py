"""
Tests for the in-memory store that keeps the extracted CV text between
"upload my CV" and "match this vacancy".
"""

from __future__ import annotations

import sys

import pytest

sys.path.insert(0, ".")

from application.services.cv_text_store import CvTextStore


class FakeClock:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def test_put_returns_an_id_that_reads_back_the_same_text() -> None:
    store = CvTextStore()

    cv_id = store.put("CV en texto")

    assert store.get(cv_id) == "CV en texto"


def test_ids_are_unique_per_put() -> None:
    store = CvTextStore()

    assert store.put("a") != store.put("a")


def test_unknown_id_returns_none() -> None:
    assert CvTextStore().get("no-existe") is None


def test_entry_expires_after_the_ttl() -> None:
    clock = FakeClock()
    store = CvTextStore(ttl_seconds=60.0, clock=clock)
    cv_id = store.put("CV")

    clock.advance(61.0)

    assert store.get(cv_id) is None


def test_entry_is_alive_before_the_ttl() -> None:
    clock = FakeClock()
    store = CvTextStore(ttl_seconds=60.0, clock=clock)
    cv_id = store.put("CV")

    clock.advance(59.0)

    assert store.get(cv_id) == "CV"


def test_expired_entries_do_not_pile_up() -> None:
    clock = FakeClock()
    store = CvTextStore(ttl_seconds=60.0, clock=clock)
    store.put("uno")
    clock.advance(61.0)
    store.put("dos")

    assert len(store) == 1


def test_store_is_bounded_and_evicts_the_oldest_entry() -> None:
    clock = FakeClock()
    store = CvTextStore(ttl_seconds=3600.0, clock=clock, max_entries=2)

    first = store.put("uno")
    clock.advance(1.0)
    second = store.put("dos")
    clock.advance(1.0)
    third = store.put("tres")

    assert store.get(first) is None
    assert store.get(second) == "dos"
    assert store.get(third) == "tres"
    assert len(store) == 2


def test_empty_text_is_rejected() -> None:
    with pytest.raises(ValueError):
        CvTextStore().put("   ")
