"""
Tests for the job-search domain: relative-age parsing, query validation,
posting entity defaults and the ``JobSearchProvider`` port contract.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, ".")

from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled
from domain.relative_age import parse_relative_age
from ports.job_search import JobSearchProvider


# ---------------------------------------------------------------------------
# parse_relative_age — every unit the LinkedIn guest cards actually emit.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hace 4 minutos", timedelta(minutes=4)),
        ("Hace 13 minutos", timedelta(minutes=13)),
        ("Hace 50 minutos", timedelta(minutes=50)),
        ("Hace 4 horas", timedelta(hours=4)),
        ("Hace 2 días", timedelta(days=2)),
        ("Hace 2 semanas", timedelta(weeks=2)),
        ("Hace 3 meses", timedelta(days=90)),
        ("Hace 1 año", timedelta(days=365)),
        # Singular words, Spanish and English.
        ("Hace un minuto", timedelta(minutes=1)),
        ("Hace una hora", timedelta(hours=1)),
        ("Hace un día", timedelta(days=1)),
        ("Hace una semana", timedelta(weeks=1)),
        ("4 minutes ago", timedelta(minutes=4)),
        ("5 hours ago", timedelta(hours=5)),
        ("2 days ago", timedelta(days=2)),
        ("2 weeks ago", timedelta(weeks=2)),
        ("one hour ago", timedelta(hours=1)),
        # Casing and padding must not matter.
        ("  hace   2   DÍAS  ", timedelta(days=2)),
    ],
)
def test_parse_relative_age_known_formats(text: str, expected: timedelta) -> None:
    assert parse_relative_age(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "Hace",
        "Hace minutos",
        "hace 2 lustros",
        "2 fortnights ago",
        "Recién publicado",
        "2026-12-04",
        "Hace -3 horas",
    ],
)
def test_parse_relative_age_unknown_returns_none(text: str) -> None:
    assert parse_relative_age(text) is None


def test_parse_relative_age_is_case_and_accent_tolerant() -> None:
    assert parse_relative_age("Hace 2 dias") == timedelta(days=2)
    assert parse_relative_age("HACE 2 DÍAS") == timedelta(days=2)


# ---------------------------------------------------------------------------
# JobQuery validation.
# ---------------------------------------------------------------------------


def test_job_query_defaults() -> None:
    query = JobQuery(keywords="desarrollador de software")
    assert query.location is None
    assert query.freshness_seconds is None
    assert query.start == 0


@pytest.mark.parametrize("keywords", ["", "   ", "\n\t "])
def test_job_query_rejects_empty_keywords(keywords: str) -> None:
    with pytest.raises(ValueError, match="keywords"):
        JobQuery(keywords=keywords)


@pytest.mark.parametrize("freshness", [0, -1, -3600])
def test_job_query_rejects_non_positive_freshness(freshness: int) -> None:
    with pytest.raises(ValueError, match="freshness_seconds"):
        JobQuery(keywords="dev", freshness_seconds=freshness)


def test_job_query_rejects_negative_start() -> None:
    with pytest.raises(ValueError, match="start"):
        JobQuery(keywords="dev", start=-1)


# ---------------------------------------------------------------------------
# JobPosting entity.
# ---------------------------------------------------------------------------


def test_job_posting_optional_fields_default_to_empty() -> None:
    posting = JobPosting(
        id="1",
        title="Dev",
        company="Acme",
        location="Cali",
        url="https://example.test/1",
        source="linkedin_guest",
    )
    assert posting.age_text is None
    assert posting.posted_at is None
    assert posting.description is None
    assert posting.criteria == {}
    assert posting.applicants_text is None


def test_job_posting_criteria_are_not_shared_between_instances() -> None:
    first = JobPosting(id="1", title="a", company="b", location="c", url="d", source="e")
    second = JobPosting(id="2", title="a", company="b", location="c", url="d", source="e")
    first.criteria["Nivel de antigüedad"] = "Intermedio"
    assert second.criteria == {}


# ---------------------------------------------------------------------------
# Errors and port contract.
# ---------------------------------------------------------------------------


def test_throttled_error_is_a_job_search_error() -> None:
    assert issubclass(JobSearchThrottled, JobSearchError)


def test_fake_provider_satisfies_the_port() -> None:
    class FakeProvider:
        provider_name = "fake"

        def search(self, query: JobQuery) -> list[JobPosting]:
            return []

        def get_detail(self, job_id: str) -> JobPosting | None:
            return None

    assert isinstance(FakeProvider(), JobSearchProvider)


def test_object_without_search_does_not_satisfy_the_port() -> None:
    class NotAProvider:
        provider_name = "nope"

    assert not isinstance(NotAProvider(), JobSearchProvider)


def test_posted_at_derivation_uses_injected_now() -> None:
    """The provider owns the clock; the domain only exposes the delta."""
    now = datetime(2026, 12, 4, 12, 0, 0)
    delta = parse_relative_age("Hace 4 horas")
    assert delta is not None
    assert now - delta == datetime(2026, 12, 4, 8, 0, 0)
