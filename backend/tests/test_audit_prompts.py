"""
backend.tests.test_audit_prompts
=================================

Tests for the domain-aware audit prompt builder (`audit_prompts.py`).

Covers:
  * Tech audit prompt preserves the v2.5 vocabulary (FastAPI / Docker /
    Pytest / CI/CD anchors).
  * HR audit prompt carries HR markers and DOES NOT recommend tech-only
    artifacts like 'Docker' or 'Kubernetes'.
  * Psychology audit prompt carries psychometrics markers and DOES NOT
    recommend tech-only artifacts.
  * Each prompt embeds the game's ES skill taxonomy in the system prompt.
  * JSON example in the audit prompt uses per-game seeds so the response
    shape stays consistent across domains.
  * Unknown game names fall back to tech seeds (safe default).

Run with:
    cd backend && pytest tests/test_audit_prompts.py -v
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from domain_games import GAMES, get_game  # noqa: E402
from domain.audit_prompts import (  # noqa: E402
    build_audit_prompt,
    normalize_match_alignment,
    parse_match_context,
)


RESUME_TEXT = "Sample resume text used in tests."
JD_TEXT = "Sample job description used in tests."


def _build(game_name: str) -> str:
    return build_audit_prompt(RESUME_TEXT, JD_TEXT, GAMES[game_name])


# ---------------------------------------------------------------------------
# Tech (legacy preservation)
# ---------------------------------------------------------------------------


def test_tech_audit_prompt_preserves_v25_anchors():
    """Tech audit must keep the legacy v2.5 inventory so existing callers
    (who do not pass domain_game) get identical vocabulary."""
    prompt = _build("tech")
    # The legacy v2.5 inventory:
    legacy = [
        "Python",
        "FastAPI",
        "React",
        "SQL",
        "Docker",
        "Pytest",
        "CI/CD",
    ]
    for marker in legacy:
        assert marker in prompt, f"tech audit prompt missing legacy marker {marker!r}"


def test_tech_audit_prompt_embeds_tech_label():
    prompt = _build("tech")
    assert GAMES["tech"].label_es in prompt


# ---------------------------------------------------------------------------
# HR / Recruiting
# ---------------------------------------------------------------------------


def test_hr_audit_prompt_uses_hr_seed_keywords():
    prompt = _build("hr_recruiting")
    hr_anchors = ["Workday", "LinkedIn Recruiter", "Entrevista por Competencias",
                  "Greenhouse", "Boolean Search", "Sourcing Pipeline"]
    for marker in hr_anchors:
        assert marker in prompt, f"hr audit prompt missing required marker {marker!r}"


def test_hr_audit_prompt_does_not_mention_docker_in_recommendation():
    """Specifically: actionable_tips must NOT recommend 'add Docker' on HR."""
    prompt = _build("hr_recruiting")
    # The action tip from v2.5 was:
    #   "Añade la palabra clave 'Docker' si posees conocimientos en contenedores."
    # If we see literal Docker mention, the legacy leak is still there.
    assert "añade la palabra clave 'Docker'" not in prompt.lower()
    assert "add 'Docker'" not in prompt
    assert "**docker**" not in prompt.lower()


def test_hr_audit_prompt_embeds_hr_label_and_taxonomy():
    prompt = _build("hr_recruiting")
    g = GAMES["hr_recruiting"]
    assert g.label_es in prompt
    for category in g.skill_taxonomy_es[:3]:
        assert category in prompt, (
            f"hr audit prompt missing ES taxonomy category {category!r}"
        )


# ---------------------------------------------------------------------------
# Psychology
# ---------------------------------------------------------------------------


def test_psych_audit_prompt_uses_psych_seed_keywords():
    prompt = _build("psychology")
    psych_anchors = ["16PF", "Entrevista por Competencias",
                     "consentimiento informado", "BDI-II", "psicoeducación", "TCC"]
    for marker in psych_anchors:
        assert marker in prompt, f"psych audit prompt missing required marker {marker!r}"


def test_psych_audit_prompt_does_not_mention_docker_in_recommendation():
    prompt = _build("psychology")
    assert "añade la palabra clave 'Docker'" not in prompt.lower()
    assert "add 'Docker'" not in prompt
    assert "**docker**" not in prompt.lower()


def test_psych_audit_prompt_embeds_psych_label_and_taxonomy():
    prompt = _build("psychology")
    g = GAMES["psychology"]
    assert g.label_es in prompt
    for category in g.skill_taxonomy_es[:3]:
        assert category in prompt, (
            f"psych audit prompt missing ES taxonomy category {category!r}"
        )


# ---------------------------------------------------------------------------
# General (service / commercial)
# ---------------------------------------------------------------------------


def test_general_audit_prompt_uses_service_seed_keywords():
    prompt = _build("general")
    general_anchors = ["Atención al cliente", "Cierre de ventas", "Manejo de caja",
                       "Merchandising", "Punto de venta (POS)",
                       "Fidelización de clientes"]
    for marker in general_anchors:
        assert marker in prompt, (
            f"general audit prompt missing required marker {marker!r}"
        )


def test_general_audit_prompt_embeds_general_label_and_taxonomy():
    prompt = _build("general")
    g = GAMES["general"]
    assert g.label_es in prompt
    for category in g.skill_taxonomy_es[:3]:
        assert category in prompt, (
            f"general audit prompt missing ES taxonomy category {category!r}"
        )


# ---------------------------------------------------------------------------
# Cross-cutting: each prompt mentions the game's vocabulary
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "game_name, must_have_together",
    [
        ("tech", "Lenguajes & Frameworks"),
        ("hr_recruiting", "ATS & CRM"),
        ("psychology", "Psicotécnicas"),
        ("general", "Atención al Cliente & Ventas"),
    ],
)
def test_each_audit_prompt_embeds_a_taxonomy_category(game_name, must_have_together):
    """Smoke check that the composed prompt carries an unmistakable taxonomy
    marker for each domain so the LLM can't fall back to the generic
    'compuTrabajo / Workday / Greenhouse' tech-only vocabulary."""
    prompt = _build(game_name)
    assert must_have_together in prompt


# ---------------------------------------------------------------------------
# JSON example shape uses per-game seeds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "game_name, expected_marker",
    [
        ("tech", "Pytest"),  # legacy v2.5 inventory item
        ("hr_recruiting", "Greenhouse"),
        ("psychology", "BDI-II"),
    ],
)
def test_audit_json_example_carries_per_game_seed_marker(game_name, expected_marker):
    """The JSON example inside the prompt must use the per-game seeds so
    the LLM is anchored to the right vocabulary."""
    prompt = _build(game_name)
    assert expected_marker in prompt


# ---------------------------------------------------------------------------
# Unknown / accidental game names: fallback
# ---------------------------------------------------------------------------


def test_audit_prompt_unknown_game_falls_back_to_tech_seeds():
    """If a caller passes a DomainGame with an unknown `.name`, the seed
    selection must fall back to the tech inventory (safe default)."""
    class _FakeGame:
        name = "unknown-game"
        label_es = "Desconocido"

        @property
        def skill_taxonomy_es(self):
            return ["Categoria de prueba"]

    prompt = build_audit_prompt(RESUME_TEXT, JD_TEXT, _FakeGame())
    # The safe default keeps tech inventory available.
    assert "Docker" in prompt
    assert "Pytest" in prompt


# ---------------------------------------------------------------------------
# Match context: the gaps of the deep match are crossed against the CV
# ---------------------------------------------------------------------------


MATCH_CONTEXT = {
    "score": 85,
    "gaps": ["No menciona PostgreSQL", "Le falta experiencia con Docker"],
    "strengths": ["Python y FastAPI"],
}


def test_audit_prompt_without_match_context_is_unchanged():
    """Without a match context the prompt must be EXACTLY the one it was:
    no match block, no request for the alignment."""
    prompt = build_audit_prompt(RESUME_TEXT, JD_TEXT, GAMES["tech"])
    assert "MATCH CONTEXT" not in prompt
    assert "match_alignment" not in prompt
    # An explicit ``None`` changes nothing either.
    assert build_audit_prompt(RESUME_TEXT, JD_TEXT, GAMES["tech"], None) == prompt


def test_audit_prompt_with_match_context_keeps_the_base_prompt():
    """With a context the base prompt is still there: the match block is
    ADDED, not a replacement."""
    base = build_audit_prompt(RESUME_TEXT, JD_TEXT, GAMES["tech"])
    prompt = build_audit_prompt(RESUME_TEXT, JD_TEXT, GAMES["tech"], MATCH_CONTEXT)
    assert prompt.startswith(base)
    assert "MATCH CONTEXT" in prompt
    assert "match_alignment" in prompt
    # The gaps and the score of the match travel to the auditor.
    assert "85" in prompt
    for gap in MATCH_CONTEXT["gaps"]:
        assert gap in prompt
    for strength in MATCH_CONTEXT["strengths"]:
        assert strength in prompt


def test_audit_prompt_with_match_context_keeps_the_existing_json_example():
    """The existing response contract must survive: the same keys, the
    same per-game seeds."""
    prompt = build_audit_prompt(RESUME_TEXT, JD_TEXT, GAMES["tech"], MATCH_CONTEXT)
    for key in (
        "ats_score",
        "match_level",
        "matched_keywords",
        "missing_keywords",
        "ai_detection_score",
        "ai_tone_verdict",
        "ai_humanize_tips",
        "ats_formatting_score",
        "actionable_tips",
    ):
        assert f'"{key}"' in prompt


# ---------------------------------------------------------------------------
# parse_match_context
# ---------------------------------------------------------------------------


def test_parse_match_context_reads_the_json_the_frontend_sends():
    import json

    raw = json.dumps(MATCH_CONTEXT)
    parsed = parse_match_context(raw)
    assert parsed == MATCH_CONTEXT


def test_parse_match_context_ignores_garbage():
    assert parse_match_context(None) is None
    assert parse_match_context("") is None
    assert parse_match_context("   ") is None
    assert parse_match_context("not json at all") is None
    assert parse_match_context("[1, 2, 3]") is None


def test_parse_match_context_drops_unusable_items_and_clamps_the_score():
    parsed = parse_match_context(
        '{"score": 250, "gaps": ["ok", 42, "  "], "strengths": "not a list"}'
    )
    assert parsed is not None
    assert parsed["score"] == 100
    assert parsed["gaps"] == ["ok"]
    assert parsed["strengths"] == []


def test_parse_match_context_without_anything_usable_is_none():
    assert parse_match_context('{"score": 0, "gaps": [], "strengths": []}') is None


# ---------------------------------------------------------------------------
# normalize_match_alignment
# ---------------------------------------------------------------------------


def test_normalize_match_alignment_adds_the_object_when_the_model_omits_it():
    audit = {"ats_score": 88}
    normalized = normalize_match_alignment(audit, MATCH_CONTEXT)
    assert normalized["ats_score"] == 88, "the answer must stay additive"
    assert normalized["match_alignment"] == {
        "match_score": 85,
        "gaps_closed": [],
        "gaps_open": MATCH_CONTEXT["gaps"],
    }


def test_normalize_match_alignment_keeps_the_model_answer():
    audit = {
        "ats_score": 88,
        "match_alignment": {
            "match_score": 85,
            "gaps_closed": ["No menciona PostgreSQL"],
            "gaps_open": ["Le falta experiencia con Docker"],
        },
    }
    normalized = normalize_match_alignment(audit, MATCH_CONTEXT)
    assert normalized["match_alignment"]["gaps_closed"] == ["No menciona PostgreSQL"]
    assert normalized["match_alignment"]["gaps_open"] == [
        "Le falta experiencia con Docker"
    ]


def test_normalize_match_alignment_derives_the_open_gaps():
    """The model closed one gap and did not say which ones are open: the
    ones it did not confirm are, by definition, still open."""
    audit = {"match_alignment": {"gaps_closed": ["No menciona PostgreSQL"]}}
    normalized = normalize_match_alignment(audit, MATCH_CONTEXT)
    assert normalized["match_alignment"]["match_score"] == 85
    assert normalized["match_alignment"]["gaps_open"] == [
        "Le falta experiencia con Docker"
    ]
