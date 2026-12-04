"""
Tests for the deterministic pre-score used to order a result list by
match without calling an LLM.

Function words ("de", "the") and role words ("developer", "ingeniero")
are excluded from the keyword set: every posting names a role, so they
carry no signal about how well a specific CV fits.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from domain.job_prescore import prescore_title

CV = (
    "Desarrollador backend con Python, FastAPI y PostgreSQL. "
    "Experiencia con Docker, React y CI/CD. Inglés intermedio."
)


def test_every_title_keyword_present_in_the_cv_scores_100() -> None:
    result = prescore_title("Python FastAPI Developer", CV)

    assert result.score == 100
    assert result.matched_keywords == ("python", "fastapi")
    assert result.missing_keywords == ()


def test_no_overlap_scores_zero() -> None:
    result = prescore_title("Ruby on Rails Engineer", CV)

    assert result.score == 0
    assert result.matched_keywords == ()
    assert result.missing_keywords == ("ruby", "rails")


def test_partial_overlap_scores_proportionally() -> None:
    result = prescore_title("Python Ruby Developer", CV)

    assert result.matched_keywords == ("python",)
    assert result.missing_keywords == ("ruby",)
    assert result.score == 50


def test_accents_and_case_are_ignored() -> None:
    assert prescore_title("Ingeniero de Datos", "ingeniero de datos").score == 100


def test_function_and_role_words_are_not_keywords() -> None:
    result = prescore_title("Desarrollador de Software", "python")

    assert result.missing_keywords == ("software",)
    assert result.matched_keywords == ()


def test_empty_title_scores_zero_without_keywords() -> None:
    result = prescore_title("", CV)

    assert result.score == 0
    assert result.matched_keywords == ()
    assert result.missing_keywords == ()


def test_title_with_only_function_and_role_words_scores_zero() -> None:
    result = prescore_title("Desarrollador de Software Senior", CV)

    assert result.score == 0
    assert result.missing_keywords == ("software",)


def test_empty_cv_scores_zero() -> None:
    result = prescore_title("Python Docker Engineer", "")

    assert result.score == 0
    assert result.missing_keywords == ("python", "docker")


def test_short_tokens_are_ignored() -> None:
    result = prescore_title("Go AI Ruby", CV)

    assert result.missing_keywords == ("ruby",)
    assert result.score == 0


def test_technology_tokens_with_symbols_are_kept() -> None:
    result = prescore_title("C++ Node.js Engineer", "Experiencia con C++ y Node.js")

    assert result.matched_keywords == ("c++", "node.js")
    assert result.score == 100


def test_keywords_are_reported_in_title_order_without_duplicates() -> None:
    result = prescore_title("Python python Ruby", CV)

    assert result.matched_keywords == ("python",)
    assert result.missing_keywords == ("ruby",)


def test_score_is_always_between_0_and_100() -> None:
    for title in ["Python", "", "de", "Python FastAPI Docker React PostgreSQL"]:
        assert 0 <= prescore_title(title, CV).score <= 100
