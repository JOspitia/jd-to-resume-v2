"""
backend.application.services.job_match_service
==============================================

Deep match between one vacancy and the CV the user uploaded.

The pre-score (:mod:`domain.job_prescore`) ranks a list cheaply; this
service is the expensive, on-demand explanation for the vacancy the user
actually picked: it fetches the full posting, asks the LLM and normalizes
the answer. One LLM call per request, never per result.
"""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

from application.services.cv_text_store import CvTextStore
from domain.job_match import (
    ENGLISH_LEVELS,
    ENGLISH_LEVEL_UNKNOWN,
    CvNotFoundError,
    JobMatch,
    MatchResponseError,
    PostingNotFoundError,
)
from domain.job_match_prompts import build_match_prompt
from domain.job_posting import JobPosting


class _LLMCompleter(Protocol):
    async def complete(self, prompt: str, *, model: str | None = None) -> str: ...


class _SearchService(Protocol):
    def get_detail(self, job_id: str) -> JobPosting | None: ...


_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```")


class JobMatchService:
    """Runs the deep match for one posting and one uploaded CV."""

    def __init__(
        self,
        *,
        llm: _LLMCompleter,
        search_service: _SearchService,
        cv_store: CvTextStore,
    ) -> None:
        self._llm = llm
        self._search_service = search_service
        self._cv_store = cv_store

    async def match(self, cv_id: str, job_id: str) -> JobMatch:
        """Return the deep match, or raise a :class:`JobMatchError`.

        Provider failures (:class:`~domain.job_posting.JobSearchError`)
        propagate untouched so the caller can answer 503.
        """
        cv_text = self._cv_store.get(cv_id)
        if cv_text is None:
            raise CvNotFoundError(
                f"CV {cv_id!r} is unknown or expired; upload the CV again."
            )

        posting = self._search_service.get_detail(job_id)
        if posting is None:
            raise PostingNotFoundError(f"Job posting {job_id!r} was not found.")

        content = await self._llm.complete(build_match_prompt(cv_text, posting))
        return self._parse(job_id, content)

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _parse(job_id: str, content: str) -> JobMatch:
        clean = content.strip()
        fence = _FENCE_RE.search(clean)
        if fence:
            clean = fence.group(1)

        try:
            parsed = json.loads(clean)
        except (TypeError, ValueError) as exc:
            raise MatchResponseError(f"Match response was not valid JSON: {exc}") from exc

        if isinstance(parsed, list) and parsed:
            parsed = parsed[0]
        if not isinstance(parsed, dict):
            raise MatchResponseError(
                f"Match response was not an object (got {type(parsed).__name__})."
            )

        return JobMatch(
            job_id=job_id,
            score=_coerce_score(parsed.get("score")),
            summary=_coerce_text(parsed.get("summary")),
            strengths=_coerce_str_list(parsed.get("strengths")),
            gaps=_coerce_str_list(parsed.get("gaps")),
            english_level_required=_coerce_english_level(parsed.get("english_level_required")),
            recommendation=_coerce_text(parsed.get("recommendation")),
        )


def _coerce_score(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise MatchResponseError(f"Match score must be a number, got {value!r}.")
    try:
        score = int(round(float(value)))
    except (TypeError, ValueError) as exc:
        raise MatchResponseError(f"Match score must be a number, got {value!r}.") from exc
    return max(0, min(100, score))


def _coerce_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _coerce_str_list(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def _coerce_english_level(value: Any) -> str:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ENGLISH_LEVELS:
            return normalized
    return ENGLISH_LEVEL_UNKNOWN


__all__ = ["JobMatchService"]
