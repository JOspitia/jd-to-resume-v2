"""
backend.domain.job_match
========================

Entity and errors for the deep vacancy-to-CV match (the LLM-backed one).
"""

from __future__ import annotations

from dataclasses import dataclass

ENGLISH_LEVELS = ("none", "b1", "b2", "c1", "c2")
ENGLISH_LEVEL_UNKNOWN = "unknown"


class JobMatchError(RuntimeError):
    """Base class for match failures."""


class CvNotFoundError(JobMatchError):
    """The ``cv_id`` is unknown or expired: the CV must be uploaded again."""


class PostingNotFoundError(JobMatchError):
    """No provider has a posting with that id."""


class MatchResponseError(JobMatchError):
    """The LLM answered something that is not a usable match payload."""


@dataclass(frozen=True)
class JobMatch:
    """Deep match between one posting and one CV.

    ``english_level_required`` is what the posting demands, so a candidate
    can filter out vacancies above their own level; ``unknown`` means the
    posting does not say.
    """

    job_id: str
    score: int
    summary: str
    strengths: tuple[str, ...]
    gaps: tuple[str, ...]
    english_level_required: str
    recommendation: str


__all__ = [
    "ENGLISH_LEVELS",
    "ENGLISH_LEVEL_UNKNOWN",
    "CvNotFoundError",
    "JobMatch",
    "JobMatchError",
    "MatchResponseError",
    "PostingNotFoundError",
]
