"""
backend.schemas.job_models
==========================

HTTP request/response models for the job-search endpoints. Kept apart
from ``schemas.api_models`` because they describe a different bounded
context (vacancy search, not resume tailoring).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

LanguageFilter = Literal["any", "es", "en"]
ModalityFilter = Literal["any", "remote", "onsite", "hybrid"]
SortOrder = Literal["recent", "match"]


class JobSearchRequest(BaseModel):
    """Body of ``POST /api/jobs/search``."""

    keywords: str = Field(description="Role or skills to search for")
    location: Optional[str] = Field(default=None, description="City, region or country")
    freshness_seconds: Optional[int] = Field(
        default=None, gt=0, description="Only postings published within this window"
    )
    start: int = Field(default=0, ge=0, description="Zero-based pagination offset")
    language: LanguageFilter = Field(default="any", description="Posting language filter")
    modality: ModalityFilter = Field(default="any", description="Work modality filter")
    cv_id: Optional[str] = Field(
        default=None, description="CV to score the postings against (from POST /api/jobs/cv)"
    )
    sort: SortOrder = Field(default="recent", description="Ordering of the result list")

    @field_validator("keywords")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("keywords must not be blank")
        return stripped


class JobPrescoreOut(BaseModel):
    """Deterministic pre-score of one posting against the uploaded CV."""

    score: int
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)


class JobPostingOut(BaseModel):
    """One posting as the API exposes it, with derived fields."""

    id: str
    title: str
    company: str
    location: str
    url: str
    source: str
    age_text: Optional[str] = None
    posted_at: Optional[datetime] = None
    modality: str
    language: str
    description: Optional[str] = None
    criteria: dict[str, str] = Field(default_factory=dict)
    applicants_text: Optional[str] = None
    prescore: Optional[JobPrescoreOut] = Field(
        default=None, description="Pre-score against the uploaded CV; null without one"
    )


class JobSearchMeta(BaseModel):
    """How the result was obtained, so the UI can be honest about it."""

    source: str
    cached: bool
    stale: bool
    count: int


class JobSearchResponse(BaseModel):
    postings: list[JobPostingOut]
    meta: JobSearchMeta


class CvUploadResponse(BaseModel):
    """Answer of ``POST /api/jobs/cv``: the handle of the stored CV."""

    cv_id: str
    characters: int
    language: str


class JobMatchRequest(BaseModel):
    """Body of ``POST /api/jobs/match``."""

    cv_id: str = Field(min_length=1, description="CV uploaded through POST /api/jobs/cv")
    job_id: str = Field(min_length=1, description="Posting to match the CV against")


class JobMatchOut(BaseModel):
    """Deep match between one posting and the uploaded CV."""

    job_id: str
    score: int
    summary: str
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    english_level_required: str
    recommendation: str


__all__ = [
    "CvUploadResponse",
    "JobMatchOut",
    "JobMatchRequest",
    "JobPostingOut",
    "JobPrescoreOut",
    "JobSearchMeta",
    "JobSearchRequest",
    "JobSearchResponse",
    "LanguageFilter",
    "ModalityFilter",
    "SortOrder",
]
