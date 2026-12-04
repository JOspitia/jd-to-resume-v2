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

    @field_validator("keywords")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("keywords must not be blank")
        return stripped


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


class JobSearchMeta(BaseModel):
    """How the result was obtained, so the UI can be honest about it."""

    source: str
    cached: bool
    stale: bool
    count: int


class JobSearchResponse(BaseModel):
    postings: list[JobPostingOut]
    meta: JobSearchMeta


__all__ = [
    "JobPostingOut",
    "JobSearchMeta",
    "JobSearchRequest",
    "JobSearchResponse",
    "LanguageFilter",
    "ModalityFilter",
]
