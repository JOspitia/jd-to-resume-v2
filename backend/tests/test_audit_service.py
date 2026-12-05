"""
backend.tests.test_audit_service
=================================

Tests for the ATS-audit service (`application/services/audit_service.py`).

The service is the single source of truth of the ATS-audit LLM call. Two
things are covered here:

  * WITHOUT a match context the service behaves exactly as it always
    did: the prompt has no match block and the answer has no
    ``match_alignment`` key.
  * WITH a match context (the deep match of the vacancy the CV was
    generated for) the prompt asks the auditor to cross the gaps and the
    answer gains an additive ``match_alignment`` object — without losing
    any of the keys the answer already had.

The LLM is stubbed in-process (no network): the fake records the prompt
it received and answers with a fixed JSON.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from application.services.audit_service import AuditService  # noqa: E402
from domain_games import GAMES  # noqa: E402


RESUME_TEXT = "Jane Doe. Backend engineer with Python, FastAPI and SQL."
JD_TEXT = "Backend engineer with Python, FastAPI and PostgreSQL."

MATCH_CONTEXT = {
    "score": 85,
    "gaps": ["No menciona PostgreSQL", "Le falta experiencia con Docker"],
    "strengths": ["Python y FastAPI"],
}


class _FakeLLM:
    """Records every prompt and answers with a fixed audit JSON."""

    def __init__(self, response: dict[str, Any] | None = None) -> None:
        self.response = response or {
            "ats_score": 88,
            "match_level": "Alto",
            "matched_keywords": ["Python"],
            "missing_keywords": ["PostgreSQL"],
            "ai_detection_score": 12,
            "ai_tone_verdict": "Bajo Riesgo de IA",
            "ai_humanize_tips": ["Texto directo."],
            "ats_formatting_score": 95,
            "actionable_tips": ["Suma una metrica."],
        }
        self.calls: list[str] = []

    async def complete(self, prompt: str, *, model: str | None = None) -> str:
        self.calls.append(prompt)
        return json.dumps(self.response)


class _FakeParser:
    """A parser that answers a fixed text (no PDF, no filesystem)."""

    def extract_text(self, file_path: str) -> str:
        return RESUME_TEXT


def _service(llm: _FakeLLM) -> AuditService:
    return AuditService(llm, _FakeParser())


# ---------------------------------------------------------------------------
# Without a match context: nothing changes
# ---------------------------------------------------------------------------


class TestAuditWithoutMatchContext:
    @pytest.mark.asyncio
    async def test_prompt_has_no_match_block(self):
        llm = _FakeLLM()
        service = _service(llm)

        await service.audit_text(RESUME_TEXT, JD_TEXT, GAMES["tech"])

        assert len(llm.calls) == 1
        prompt = llm.calls[0]
        assert "MATCH CONTEXT" not in prompt
        assert "match_alignment" not in prompt

    @pytest.mark.asyncio
    async def test_answer_has_no_match_alignment(self):
        service = _service(_FakeLLM())

        audit = await service.audit_text(RESUME_TEXT, JD_TEXT, GAMES["tech"])

        assert "match_alignment" not in audit
        assert audit["ats_score"] == 88
        assert audit["matched_keywords"] == ["Python"]


# ---------------------------------------------------------------------------
# With a match context: the gaps travel to the auditor
# ---------------------------------------------------------------------------


class TestAuditWithMatchContext:
    @pytest.mark.asyncio
    async def test_prompt_carries_the_gaps_and_the_score(self):
        llm = _FakeLLM()
        service = _service(llm)

        await service.audit_text(RESUME_TEXT, JD_TEXT, GAMES["tech"], MATCH_CONTEXT)

        prompt = llm.calls[0]
        assert "MATCH CONTEXT" in prompt
        assert "match_alignment" in prompt
        for gap in MATCH_CONTEXT["gaps"]:
            assert gap in prompt

    @pytest.mark.asyncio
    async def test_answer_gains_the_match_alignment(self):
        service = _service(_FakeLLM())

        audit = await service.audit_text(
            RESUME_TEXT, JD_TEXT, GAMES["tech"], MATCH_CONTEXT
        )

        assert audit["match_alignment"] == {
            "match_score": 85,
            "gaps_closed": [],
            "gaps_open": MATCH_CONTEXT["gaps"],
        }

    @pytest.mark.asyncio
    async def test_answer_keeps_every_other_key(self):
        service = _service(_FakeLLM())

        audit = await service.audit_text(
            RESUME_TEXT, JD_TEXT, GAMES["tech"], MATCH_CONTEXT
        )

        # Additive: the alignment does not replace anything.
        assert audit["ats_score"] == 88
        assert audit["match_level"] == "Alto"
        assert audit["missing_keywords"] == ["PostgreSQL"]
        assert audit["actionable_tips"] == ["Suma una metrica."]

    @pytest.mark.asyncio
    async def test_answer_keeps_the_alignment_the_model_returned(self):
        llm = _FakeLLM(
            {
                "ats_score": 91,
                "match_alignment": {
                    "match_score": 85,
                    "gaps_closed": ["No menciona PostgreSQL"],
                    "gaps_open": ["Le falta experiencia con Docker"],
                },
            }
        )
        service = _service(llm)

        audit = await service.audit_text(
            RESUME_TEXT, JD_TEXT, GAMES["tech"], MATCH_CONTEXT
        )

        assert audit["ats_score"] == 91
        assert audit["match_alignment"]["gaps_closed"] == ["No menciona PostgreSQL"]
        assert audit["match_alignment"]["gaps_open"] == [
            "Le falta experiencia con Docker"
        ]

    @pytest.mark.asyncio
    async def test_audit_pdf_forwards_the_match_context(self):
        llm = _FakeLLM()
        service = _service(llm)

        audit = await service.audit_pdf(
            "/tmp/does-not-exist.pdf", JD_TEXT, GAMES["tech"], MATCH_CONTEXT
        )

        assert "MATCH CONTEXT" in llm.calls[0]
        assert audit["match_alignment"]["match_score"] == 85

    @pytest.mark.asyncio
    async def test_audit_pdf_without_context_answers_as_before(self):
        llm = _FakeLLM()
        service = _service(llm)

        audit = await service.audit_pdf("/tmp/does-not-exist.pdf", JD_TEXT, GAMES["tech"])

        assert "MATCH CONTEXT" not in llm.calls[0]
        assert "match_alignment" not in audit
