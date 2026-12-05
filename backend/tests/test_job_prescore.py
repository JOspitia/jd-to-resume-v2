"""
Tests for the deterministic pre-score used to order a result list by
match without calling an LLM.

The score measures what the posting **asks for**: the technologies and
the concrete skills of its title, of its criteria and of its description
(the description only when the provider already carries it in the
listing). The requirements the CV covers are what the card shows as a
coincidence; the ones it lacks are what it shows as the gap.

Function words ("de", "the") and role words ("developer", "ingeniero")
are not requirements: every posting names a role, so they carry no
signal about how well a specific CV fits. The role itself is compared in
its own component, where "engineer" and "ingeniero" do count — as the
same role.

The score is a weighted composite (requirements coverage, title match
and the criteria of the posting). A component that cannot be scored
contributes ``None`` and its weight is redistributed over the ones that
could be scored: a missing component is never counted as a zero.

The requirements are the one exception that matters: when the posting
names no requirement we could read, their weight stays in the
denominator as the question the estimate could not answer, so a posting
we could not check never claims a perfect match.
"""

from __future__ import annotations

import sys

import pytest

sys.path.insert(0, ".")

from domain.job_prescore import (
    COMPONENT_WEIGHTS,
    WEIGHT_CRITERIA_MATCH,
    WEIGHT_REQUIREMENTS_MATCH,
    WEIGHT_TITLE_MATCH,
    prescore_title,
)

CV = (
    "Desarrollador backend con Python, FastAPI y PostgreSQL. "
    "Experiencia con Docker, React y CI/CD. Inglés intermedio."
)

#: A complete CV that also names the word "desarrollo": the measurement
#: the user reported — a two-word title whose two words are both in the
#: CV scored 100 on the old keyword component.
CV_COMPLETO = (
    "Desarrollador de software con 5 años de experiencia en desarrollo "
    "backend con Django, PostgreSQL, Docker, AWS y CI/CD. Inglés B2."
)


def _component(result, name: str):
    for component in result.components:
        if component.name == name:
            return component
    raise AssertionError(f"the component {name!r} is missing")


def test_every_requirement_present_in_the_cv_scores_100() -> None:
    result = prescore_title("Python FastAPI Developer", CV)

    assert result.score == 100
    assert result.matched_keywords == ("python", "fastapi")
    assert result.missing_keywords == ()


def test_no_overlap_leaves_only_the_role_credit() -> None:
    """The contract changed: the score is a composite, not a plain ratio.

    The CV is a developer CV, so the role component scores while the
    requirements component scores zero. The result is not a zero, but
    it is a low score: the stack does not match.
    """
    result = prescore_title("Ruby on Rails Engineer", CV)

    assert result.matched_keywords == ()
    assert result.missing_keywords == ("ruby", "rails")
    assert result.score == 20


def test_partial_overlap_scores_proportionally() -> None:
    """The contract changed: the composite adds the role component, so
    the score is above the plain overlap ratio."""
    result = prescore_title("Python Ruby Developer", CV)

    assert result.matched_keywords == ("python",)
    assert result.missing_keywords == ("ruby",)
    assert result.score == 60


def test_accents_and_case_are_ignored() -> None:
    """The contract changed: a title with no requirement no longer
    scores 100 on its own, so the assertion compares the two spellings
    instead of a fixed number."""
    result = prescore_title("Ingeniero de Datos", "ingeniero de datos")

    assert _component(result, "title_match").value == 1.0
    assert result.score == prescore_title("Ingeniero de Datos", "INGENIERO DE DATOS").score


def test_function_and_role_words_are_not_requirements() -> None:
    """The contract changed: the card shows the requirements, not the
    vocabulary of the title. A title that names no requirement shows
    neither a coincidence nor a gap."""
    result = prescore_title("Desarrollador de Software", "python")

    assert result.missing_keywords == ()
    assert result.matched_keywords == ()


def test_empty_title_scores_zero_without_keywords() -> None:
    result = prescore_title("", CV)

    assert result.score == 0
    assert result.matched_keywords == ()
    assert result.missing_keywords == ()


def test_a_title_with_only_function_and_role_words_names_no_requirement() -> None:
    """The contract changed: the score is a composite, so a posting whose
    only keyword is unknown still gets the share of the role the CV
    does show."""
    result = prescore_title("Desarrollador de Software Senior", CV)

    assert result.missing_keywords == ()
    assert _component(result, "requirements_match").value is None
    assert result.score == 10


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


def test_requirements_are_reported_in_order_without_duplicates() -> None:
    result = prescore_title("Python python Ruby", CV)

    assert result.matched_keywords == ("python",)
    assert result.missing_keywords == ("ruby",)


def test_score_is_always_between_0_and_100() -> None:
    for title in ["Python", "", "de", "Python FastAPI Docker React PostgreSQL"]:
        assert 0 <= prescore_title(title, CV).score <= 100


# ---------------------------------------------------------------------------
# The composite.
# ---------------------------------------------------------------------------


def test_the_composite_reports_every_component() -> None:
    result = prescore_title("Python FastAPI Developer", CV)

    assert [component.name for component in result.components] == [
        "requirements_match",
        "title_match",
        "criteria_match",
    ]


def test_the_components_carry_the_documented_weights() -> None:
    assert COMPONENT_WEIGHTS == (
        ("requirements_match", WEIGHT_REQUIREMENTS_MATCH),
        ("title_match", WEIGHT_TITLE_MATCH),
        ("criteria_match", WEIGHT_CRITERIA_MATCH),
    )
    assert WEIGHT_REQUIREMENTS_MATCH == 0.60
    assert WEIGHT_TITLE_MATCH == 0.15
    assert WEIGHT_CRITERIA_MATCH == 0.25


def test_the_score_is_the_weighted_average_of_the_scored_components() -> None:
    """The requirements and the title components score 1 and 0."""
    result = prescore_title(
        "Python Docker Analista",
        "Desarrollador con Python y Docker",
    )

    assert _component(result, "requirements_match").value == 1.0
    assert _component(result, "title_match").value == 0.0
    # (0.60 * 1 + 0.15 * 0) / 0.75
    assert result.score == 80


def test_a_component_that_cannot_be_scored_is_not_a_zero() -> None:
    """Without criteria the criteria component is absent, and the score
    is still the one of a perfect match: the missing component does not
    drag the score down."""
    result = prescore_title("Python FastAPI Developer", CV)

    assert _component(result, "criteria_match").value is None
    assert result.score == 100


def test_the_weight_of_an_unscorable_component_is_redistributed() -> None:
    result = prescore_title("Python FastAPI Developer", CV)

    weights = {
        component.name: component.weight
        for component in result.components
        if component.value is not None
    }
    assert sum(weights.values()) == pytest.approx(1.0)
    assert _component(result, "criteria_match").weight == 0.0
    assert _component(result, "requirements_match").weight == pytest.approx(0.60 / 0.75)


def test_a_title_without_keywords_leaves_nothing_to_score() -> None:
    result = prescore_title("", CV)

    assert result.score == 0
    assert all(component.value is None for component in result.components)


# ---------------------------------------------------------------------------
# The requirements component: what the posting asks for.
# ---------------------------------------------------------------------------


def test_a_short_generic_title_no_longer_scores_100() -> None:
    """The old contract scored the fraction of the title's words the CV
    named: a two-word title whose words were both in the CV scored 100
    on that component alone, and the title's length decided the score.

    Now the title names no requirement: the requirements component is
    ``None`` and its weight stays in the denominator as the question the
    estimate could not answer, so the posting does not claim a perfect
    match it was never checked for.
    """
    result = prescore_title("Ingeniero de Desarrollo", CV_COMPLETO)

    assert _component(result, "requirements_match").value is None
    assert result.score < 100
    # The words of the title are not requirements: the card shows
    # neither a coincidence nor a gap.
    assert result.matched_keywords == ()
    assert result.missing_keywords == ()


def test_a_generic_title_does_not_outrank_a_posting_the_cv_covers() -> None:
    """The defect the fix is about: a short generic title used to
    outrank a specific posting whose stack the CV covers."""
    generic = prescore_title("Ingeniero de Desarrollo", CV)
    specific = prescore_title("Python FastAPI Developer", CV)

    assert specific.score > generic.score


def test_a_posting_whose_requirements_the_cv_covers_scores_above_one_it_does_not() -> None:
    covered = prescore_title("Python FastAPI Developer", CV)
    not_covered = prescore_title("Java Kubernetes Developer", CV)

    assert covered.score > not_covered.score
    assert covered.matched_keywords == ("python", "fastapi")
    assert not_covered.missing_keywords == ("java", "kubernetes")


def test_a_posting_with_no_detectable_requirement_leaves_the_component_unscored() -> None:
    """No requirement means "there is nothing to score", not "the
    posting asks for nothing": the component is ``None``."""
    result = prescore_title("Ingeniero de Desarrollo", CV)

    assert _component(result, "requirements_match").value is None
    assert _component(result, "requirements_match").weight > 0.0


def test_the_weight_of_the_unanswered_requirements_is_not_redistributed() -> None:
    """The weight of the requirements stays in the denominator when the
    posting named none: the estimate says what it could check."""
    result = prescore_title("Ingeniero de Desarrollo", CV)

    weights = {component.name: component.weight for component in result.components}
    assert weights["requirements_match"] == pytest.approx(0.60 / 0.75)
    assert weights["title_match"] == pytest.approx(0.15 / 0.75)
    assert sum(weights.values()) == pytest.approx(1.0)
    # 0.15 * 1 / 0.75
    assert result.score == 20


def test_the_generic_words_of_a_title_are_not_requirements() -> None:
    """A remote, full-stack, senior software job asks for nothing we
    could check in its title."""
    result = prescore_title(
        "Full-Stack Developer Senior - Remote Work - Software Engineer",
        CV,
    )

    assert result.matched_keywords == ()
    assert result.missing_keywords == ()


def test_the_keywords_carry_the_requirements_and_not_the_title_vocabulary() -> None:
    """What the card shows as a coincidence and as a gap are the
    requirements, never the words of the title."""
    result = prescore_title("Desarrollador Backend PHP", CV)

    assert result.matched_keywords == ()
    assert result.missing_keywords == ("php",)


def test_the_criteria_contribute_requirements() -> None:
    result = prescore_title(
        "Desarrollador Backend",
        CV,
        criteria={"Conocimientos": "Laravel y SQL"},
    )

    assert result.matched_keywords == ()
    assert result.missing_keywords == ("laravel", "sql")


def test_the_criteria_requirements_the_cv_covers_are_matched() -> None:
    result = prescore_title(
        "Desarrollador Backend",
        CV,
        criteria={"Conocimientos": "Docker y React"},
    )

    assert result.matched_keywords == ("docker", "react")
    assert result.missing_keywords == ()


def test_the_description_contributes_requirements_when_the_listing_carries_it() -> None:
    """BuscoTrabajo and Get on Board publish the description in the
    listing: the requirements of the posting are then really known."""
    result = prescore_title(
        "Desarrollador Backend",
        CV,
        description="Buscamos alguien con experiencia en PHP y Laravel.",
    )

    assert result.matched_keywords == ()
    assert result.missing_keywords == ("php", "laravel")


def test_a_description_without_technologies_leaves_the_requirements_as_they_were() -> None:
    result = prescore_title(
        "Python Developer",
        CV,
        description="Somos una empresa que Paycha.",
    )

    assert result.matched_keywords == ("python",)
    assert result.missing_keywords == ()


def test_a_posting_without_technologies_leaves_the_requirements_component_unscored() -> None:
    result = prescore_title("Ejecutivo Comercial", CV)

    assert _component(result, "requirements_match").value is None


# ---------------------------------------------------------------------------
# The title component.
# ---------------------------------------------------------------------------


def test_the_role_is_compared_across_languages() -> None:
    """A CV in Spanish shows the same role as a posting in English."""
    result = prescore_title("Ingeniero de Datos", CV)

    assert _component(result, "title_match").value == 1.0


def test_a_role_the_cv_does_not_show_scores_zero() -> None:
    result = prescore_title("Analista de Datos", CV)

    assert _component(result, "title_match").value == 0.0


def test_the_seniority_is_part_of_the_title_component() -> None:
    result = prescore_title("Senior Python Developer", CV)

    # The role matches, the seniority does not: one of the two markers.
    assert _component(result, "title_match").value == 0.5


def test_a_cv_that_shows_the_seniority_matches_the_whole_title() -> None:
    result = prescore_title("Senior Python Developer", "Desarrollador senior con Python")

    assert _component(result, "title_match").value == 1.0


def test_a_cv_without_any_role_leaves_the_title_component_unscored() -> None:
    result = prescore_title("Python Developer", "Python y PostgreSQL")

    assert _component(result, "title_match").value is None


# ---------------------------------------------------------------------------
# The criteria component.
# ---------------------------------------------------------------------------


def test_the_criteria_component_scores_the_seniority_the_cv_shows() -> None:
    result = prescore_title(
        "Desarrollador Backend",
        "Desarrollador senior con Python",
        criteria={"Nivel de experiencia": "Senior"},
    )

    assert _component(result, "criteria_match").value == 1.0


def test_the_criteria_component_scores_zero_when_the_cv_does_not_show_it() -> None:
    result = prescore_title(
        "Desarrollador Backend",
        "Desarrollador junior con Python",
        criteria={"Nivel de experiencia": "Senior"},
    )

    assert _component(result, "criteria_match").value == 0.0


def test_the_criteria_component_scores_the_language_the_cv_shows() -> None:
    result = prescore_title(
        "Desarrollador Backend",
        "Desarrollador con Python. Inglés avanzado.",
        criteria={"Idiomas": "Inglés"},
    )

    assert _component(result, "criteria_match").value == 1.0


def test_the_criteria_component_ignores_criteria_the_cv_cannot_settle() -> None:
    """The contract type and the salary are not evidence either way."""
    result = prescore_title(
        "Desarrollador Backend",
        "Desarrollador con Python",
        criteria={"Tipo de contrato": "Contrato indefinido", "Salario": "$ 3.000.000"},
    )

    assert _component(result, "criteria_match").value is None


def test_the_criteria_component_is_absent_without_criteria() -> None:
    result = prescore_title("Desarrollador Backend", "Desarrollador con Python")

    assert _component(result, "criteria_match").value is None


def test_the_criteria_lower_the_score_when_the_cv_does_not_satisfy_them() -> None:
    """The criteria component has a weight: it is not a rounding detail."""
    without = prescore_title("Python FastAPI Developer", CV)
    with_criteria = prescore_title(
        "Python FastAPI Developer",
        CV,
        criteria={"Nivel de experiencia": "Senior"},
    )

    assert without.score == 100
    assert with_criteria.score < without.score
