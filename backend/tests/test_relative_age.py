"""
Tests for the shared parser of the relative age a job board publishes.

The parser is used by every provider, so its behaviour is part of the
contract of the feature: the texts it does not understand must stay
unknown (``None``), never "just now".
"""

from __future__ import annotations

import sys
from datetime import timedelta

import pytest

sys.path.insert(0, ".")

from domain.relative_age import parse_relative_age


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hace 4 minutos", timedelta(minutes=4)),
        ("Hace 10 minutos", timedelta(minutes=10)),
        ("Hace 1 hora", timedelta(hours=1)),
        ("Hace 2 horas", timedelta(hours=2)),
        ("Hace 1 día", timedelta(days=1)),
        ("Hace 3 días", timedelta(days=3)),
        ("Hace 2 semanas", timedelta(weeks=2)),
        ("Hace 1 mes", timedelta(days=30)),
        ("Hace 2 meses", timedelta(days=60)),
        ("Hace 1 año", timedelta(days=365)),
    ],
)
def test_the_spanish_ages(text: str, expected: timedelta) -> None:
    assert parse_relative_age(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("5 minutes ago", timedelta(minutes=5)),
        ("2 hours ago", timedelta(hours=2)),
        ("3 days ago", timedelta(days=3)),
        ("1 week ago", timedelta(weeks=1)),
        ("2 months ago", timedelta(days=60)),
    ],
)
def test_the_english_ages(text: str, expected: timedelta) -> None:
    assert parse_relative_age(text) == expected


def test_the_whitespace_of_the_board_is_ignored() -> None:
    assert parse_relative_age("  Hace   2   horas ") == timedelta(hours=2)


def test_the_case_is_ignored() -> None:
    assert parse_relative_age("HACE 2 HORAS") == timedelta(hours=2)


def test_a_word_number_is_understood() -> None:
    assert parse_relative_age("Hace un mes") == timedelta(days=30)
    assert parse_relative_age("one day ago") == timedelta(days=1)


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "Hace un rato",
        "Hace 10 min",
        "Recién publicado",
        "Hace",
        "3",
        "Hace 3",
    ],
)
def test_an_age_the_parser_does_not_understand_stays_unknown(text: str | None) -> None:
    """An unknown age is never a recent posting."""
    assert parse_relative_age(text) is None


def test_an_html_entity_is_not_decoded_by_the_parser() -> None:
    """The provider decodes the markup before it parses the age."""
    assert parse_relative_age("Hace 3 d&#xED;as") is None


# ---------------------------------------------------------------------------
# The single-word ages the Colombian boards use.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ayer", timedelta(days=1)),
        ("ayer", timedelta(days=1)),
        ("AYER", timedelta(days=1)),
        ("Hoy", timedelta(0)),
        ("Anteayer", timedelta(days=2)),
        ("Yesterday", timedelta(days=1)),
        ("Today", timedelta(0)),
    ],
)
def test_single_word_ages(text: str, expected: timedelta) -> None:
    assert parse_relative_age(text) == expected


def test_single_word_age_is_not_confused_with_a_unit() -> None:
    """'ayer' is an age, not a unit: it must not be read as a count."""
    assert parse_relative_age("ayer") == timedelta(days=1)
    assert parse_relative_age("hace ayer") == timedelta(days=1)
