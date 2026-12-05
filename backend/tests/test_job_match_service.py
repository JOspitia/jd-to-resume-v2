"""
Tests for the deep vacancy-to-CV match service.

The LLM and the search service are fakes: what is under test is the
prompt contents, the response normalization and the error contract.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, ".")

from application.services.cv_text_store import CvTextStore
from application.services.job_match_service import JobMatchService
from domain.job_match import CvNotFoundError, MatchResponseError, PostingNotFoundError
from domain.job_posting import JobPosting, JobSearchThrottled


def _posting(**overrides) -> JobPosting:
    fields = {
        "id": "4482189009",
        "title": "Senior Python Developer",
        "company": "Acme",
        "location": "Cali, Valle del Cauca",
        "url": "https://example.test/4482189009",
        "source": "linkedin_guest",
        "description": "Buscamos un desarrollador Python con FastAPI y Docker.",
    }
    fields.update(overrides)
    return JobPosting(**fields)


class FakeLLM:
    def __init__(self, content):
        self.content = content
        self.prompts: list[str] = []

    async def complete(self, prompt: str, *, model: str | None = None) -> str:
        self.prompts.append(prompt)
        if isinstance(self.content, Exception):
            raise self.content
        return self.content


class FakeSearchService:
    def __init__(self, posting: JobPosting | None = None, error: Exception | None = None):
        self.posting = posting
        self.error = error
        self.requested: list[str] = []

    def get_detail(self, job_id: str):
        self.requested.append(job_id)
        if self.error is not None:
            raise self.error
        return self.posting


def _valid_payload(**overrides) -> str:
    payload = {
        "score": 78,
        "summary": "Buen ajuste para backend Python.",
        "strengths": ["Python", "FastAPI"],
        "gaps": ["Docker"],
        "english_level_required": "b2",
        "recommendation": "Postular y destacar FastAPI.",
    }
    payload.update(overrides)
    return json.dumps(payload)


def _service(llm_content, posting: JobPosting | None = None, error: Exception | None = None):
    store = CvTextStore()
    cv_id = store.put("CV con Python, FastAPI y PostgreSQL")
    search = FakeSearchService(posting=posting if posting is not None else _posting(), error=error)
    service = JobMatchService(llm=FakeLLM(llm_content), search_service=search, cv_store=store)
    return service, cv_id, search


# ---------------------------------------------------------------------------
# Happy path.
# ---------------------------------------------------------------------------


async def test_match_returns_the_parsed_result() -> None:
    service, cv_id, _ = _service(_valid_payload())

    match = await service.match(cv_id, "4482189009")

    assert match.job_id == "4482189009"
    assert match.score == 78
    assert match.summary == "Buen ajuste para backend Python."
    assert match.strengths == ("Python", "FastAPI")
    assert match.gaps == ("Docker",)
    assert match.english_level_required == "b2"
    assert match.recommendation == "Postular y destacar FastAPI."


async def test_match_strips_a_markdown_fence() -> None:
    service, cv_id, _ = _service("```json\n" + _valid_payload() + "\n```")

    assert (await service.match(cv_id, "1")).score == 78


async def test_match_unwraps_a_single_element_list() -> None:
    service, cv_id, _ = _service("[" + _valid_payload() + "]")

    assert (await service.match(cv_id, "1")).score == 78


async def test_prompt_carries_the_cv_and_the_posting() -> None:
    service, cv_id, search = _service(_valid_payload())

    await service.match(cv_id, "4482189009")

    prompt = service._llm.prompts[0]
    assert "CV con Python, FastAPI y PostgreSQL" in prompt
    assert "Senior Python Developer" in prompt
    assert "Buscamos un desarrollador Python con FastAPI y Docker." in prompt
    assert search.requested == ["4482189009"]


async def test_prompt_uses_the_criteria_when_present() -> None:
    posting = _posting(criteria={"Nivel de antigüedad": "Intermedio"})
    service, cv_id, _ = _service(_valid_payload(), posting=posting)

    await service.match(cv_id, "1")

    assert "Intermedio" in service._llm.prompts[0]


# ---------------------------------------------------------------------------
# Normalization.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("raw", "expected"), [(150, 100), (-5, 0), ("80", 80), (0, 0)])
async def test_score_is_clamped_and_coerced(raw, expected) -> None:
    service, cv_id, _ = _service(_valid_payload(score=raw))

    assert (await service.match(cv_id, "1")).score == expected


async def test_non_numeric_score_is_rejected() -> None:
    service, cv_id, _ = _service(_valid_payload(score="alto"))

    with pytest.raises(MatchResponseError):
        await service.match(cv_id, "1")


async def test_unknown_english_level_becomes_unknown() -> None:
    service, cv_id, _ = _service(_valid_payload(english_level_required="fluent"))

    assert (await service.match(cv_id, "1")).english_level_required == "unknown"


async def test_missing_optional_fields_get_safe_defaults() -> None:
    service, cv_id, _ = _service(json.dumps({"score": 40}))

    match = await service.match(cv_id, "1")

    assert match.summary == ""
    assert match.strengths == ()
    assert match.gaps == ()
    assert match.english_level_required == "unknown"
    assert match.recommendation == ""


async def test_string_list_items_are_kept_and_non_strings_dropped() -> None:
    service, cv_id, _ = _service(_valid_payload(strengths=["Python", 3, None, "Docker"]))

    assert (await service.match(cv_id, "1")).strengths == ("Python", "Docker")


# ---------------------------------------------------------------------------
# Failures.
# ---------------------------------------------------------------------------


async def test_unknown_cv_id_raises() -> None:
    service, _, _ = _service(_valid_payload())

    with pytest.raises(CvNotFoundError):
        await service.match("no-existe", "1")


async def test_unknown_posting_raises() -> None:
    store = CvTextStore()
    cv_id = store.put("CV con Python")
    service = JobMatchService(
        llm=FakeLLM(_valid_payload()),
        search_service=FakeSearchService(posting=None),
        cv_store=store,
    )

    with pytest.raises(PostingNotFoundError):
        await service.match(cv_id, "1")


async def test_throttled_provider_propagates() -> None:
    service, cv_id, _ = _service(_valid_payload(), error=JobSearchThrottled("429"))

    with pytest.raises(JobSearchThrottled):
        await service.match(cv_id, "1")


async def test_non_json_response_raises() -> None:
    service, cv_id, _ = _service("No puedo responder eso.")

    with pytest.raises(MatchResponseError):
        await service.match(cv_id, "1")


async def test_non_object_response_raises() -> None:
    service, cv_id, _ = _service('"solo un string"')

    with pytest.raises(MatchResponseError):
        await service.match(cv_id, "1")


async def test_llm_failure_propagates() -> None:
    service, cv_id, _ = _service(RuntimeError("proveedor caído"))

    with pytest.raises(RuntimeError):
        await service.match(cv_id, "1")
