"""
Tests for the deterministic posting filters: work modality and posting
language. Both run without any LLM call so the whole result list can be
filtered and ordered cheaply.
"""

from __future__ import annotations

import sys

import pytest

sys.path.insert(0, ".")

from domain.job_language import detect_posting_language
from domain.job_modality import detect_modality


# ---------------------------------------------------------------------------
# Modality.
# ---------------------------------------------------------------------------


def test_remote_marker_in_title() -> None:
    assert (
        detect_modality(
            title="Full-Stack Developer (Django + React) - Remote Work",
            location="Valle del Cauca, Colombia",
        )
        == "remote"
    )


@pytest.mark.parametrize(
    "title",
    [
        "Desarrollador Backend - Remoto",
        "Ingeniero de Datos (Teletrabajo)",
        "Senior Python Developer (Work from home)",
        "Frontend Engineer - WFH",
    ],
)
def test_remote_markers(title: str) -> None:
    assert detect_modality(title=title, location="Bogotá") == "remote"


@pytest.mark.parametrize(
    "description",
    [
        "Modalidad 100% remoto.",
        "Trabajo remoto desde cualquier ciudad.",
        "Fully remote position.",
    ],
)
def test_remote_marker_in_description(description: str) -> None:
    assert detect_modality(title="Desarrollador", location="Cali", description=description) == "remote"


@pytest.mark.parametrize(
    "description",
    ["Modalidad híbrida.", "Esquema hibrido 3 días en oficina.", "Hybrid work model."],
)
def test_hybrid_markers(description: str) -> None:
    assert detect_modality(title="Desarrollador", location="Cali", description=description) == "hybrid"


@pytest.mark.parametrize(
    "description",
    ["Trabajo presencial en nuestra sede.", "On-site position in Cali.", "Presencial, tiempo completo."],
)
def test_onsite_markers(description: str) -> None:
    assert detect_modality(title="Desarrollador", location="Cali", description=description) == "onsite"


def test_hybrid_wins_over_remote_and_onsite() -> None:
    assert (
        detect_modality(
            title="Desarrollador",
            location="Cali",
            description="Modalidad híbrida: días remotos y días presenciales.",
        )
        == "hybrid"
    )


@pytest.mark.parametrize(
    "label",
    [
        "Presencial y remoto",
        "Remoto y presencial",
        "Presencial/Remoto",
        "Presencial, remoto",
        "Presencial y/o remoto",
        "Modalidad: Presencial y remoto",
        "Híbrido",
        "Mixto",
    ],
)
def test_the_colombian_hybrid_wording_is_hybrid(label: str) -> None:
    """The Colombian boards publish "Presencial y remoto" for a hybrid
    scheme: the company offers both."""
    assert detect_modality(title="Desarrollador", location="Cali", description=label) == "hybrid"


def test_the_colombian_hybrid_wording_is_read_from_the_criteria() -> None:
    assert (
        detect_modality(
            title="Desarrollador",
            location="Cali",
            criteria={"Modalidad": "Presencial y remoto"},
        )
        == "hybrid"
    )


@pytest.mark.parametrize(
    "description",
    [
        "Puedes trabajar remoto o presencial.",
        "Trabajo presencial o remoto según el día.",
    ],
)
def test_an_exclusive_pair_of_modalities_is_unknown(description: str) -> None:
    """An exclusive conjunction offers a choice: it is not a hybrid
    scheme, and it is not a guess either."""
    assert (
        detect_modality(title="Desarrollador", location="Cali", description=description)
        == "unknown"
    )


def test_two_modalities_in_two_sentences_are_unknown() -> None:
    """A label that names the two modalities together is a hybrid; two
    sentences that each name one are not."""
    assert (
        detect_modality(
            title="Desarrollador",
            location="Cali",
            description="El trabajo es presencial. También hay posiciones remoto.",
        )
        == "unknown"
    )


def test_remote_and_onsite_without_hybrid_is_unknown() -> None:
    """Contradictory text must not be guessed: unknown keeps it out of the
    remote filter without claiming it is on-site either."""
    assert (
        detect_modality(
            title="Desarrollador",
            location="Cali",
            description="Puedes trabajar remoto o presencial.",
        )
        == "unknown"
    )


def test_no_marker_is_unknown() -> None:
    assert detect_modality(title="Desarrollador de Software", location="Cali, Valle del Cauca") == "unknown"


def test_modality_reads_criteria_values() -> None:
    assert (
        detect_modality(
            title="Desarrollador",
            location="Cali",
            criteria={"Tipo de empleo": "Jornada completa, modalidad remoto"},
        )
        == "remote"
    )


def test_modality_ignores_markers_inside_other_words() -> None:
    """'remoto' must not match inside an unrelated token."""
    assert detect_modality(title="Desarrollador", location="Cali", description="Remotoya no aplica") == "unknown"


# ---------------------------------------------------------------------------
# Language.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "Desarrollador/a Mobile Flutter (Senior)",
        "Ingeniero de Datos",
        "Analista de Seguridad",
        "Programador Backend",
    ],
)
def test_spanish_titles(title: str) -> None:
    assert detect_posting_language(title) == "es"


@pytest.mark.parametrize(
    "title",
    [
        "Senior Python Developer",
        "Software Engineer (Neo4j)",
        "Data Analyst",
        "Backend Programmer",
    ],
)
def test_english_titles(title: str) -> None:
    assert detect_posting_language(title) == "en"


def test_mixed_title_is_unknown() -> None:
    assert detect_posting_language("Desarrollador / Developer") == "unknown"


def test_title_without_markers_is_unknown() -> None:
    assert detect_posting_language("FullStack") == "unknown"


def test_empty_title_is_unknown() -> None:
    assert detect_posting_language("") == "unknown"


def test_long_description_overrides_title_heuristic() -> None:
    english_description = (
        "We are looking for a backend engineer to join our platform team. "
        "You will work with Python, PostgreSQL and Docker, and you will own "
        "the services that power our billing pipeline. The team works in "
        "English and reviews code daily. We value clear communication and "
        "pragmatic technical decisions. Apply if you have at least three "
        "years of experience building and operating production services."
    )
    assert detect_posting_language("Desarrollador Backend", description=english_description) == "en"


def test_short_description_falls_back_to_the_title() -> None:
    assert detect_posting_language("Senior Python Developer", description="Remote work") == "en"
