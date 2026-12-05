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

from pydantic import BaseModel, Field, field_validator, model_validator

LanguageFilter = Literal["any", "es", "en"]
ModalityFilter = Literal["any", "remote", "onsite", "hybrid"]
SortOrder = Literal["recent", "match"]


class JobSearchRequest(BaseModel):
    """Body of ``POST /api/jobs/search``."""

    keywords: Optional[str] = Field(
        default=None,
        description="Role or skills to search for; optional when cv_id is provided",
    )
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
    per_provider_limit: Optional[int] = Field(
        default=None,
        gt=0,
        le=100,
        description=(
            "How many postings each source contributes to the page "
            "(the default of the service is 25)"
        ),
    )
    page_size: Optional[int] = Field(
        default=None,
        gt=0,
        le=100,
        description="Maximum number of postings returned per display page (sliced from cache)",
    )

    @model_validator(mode="after")
    def _require_keywords_or_cv(self) -> "JobSearchRequest":
        stripped = (self.keywords or "").strip()
        self.keywords = stripped or None
        if not self.keywords and not self.cv_id:
            raise ValueError("keywords must not be blank unless cv_id is provided")
        return self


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
    scored_with_description: bool = Field(
        default=False,
        description=(
            "Whether the pre-score was measured with the description of the "
            "posting. When it is false the estimate only saw the title and the "
            "criteria, so it can be lower than the real fit."
        ),
    )


class JobSourceCount(BaseModel):
    """How many postings one source contributed to the answer."""

    source: str
    count: int


class JobSourceFailure(BaseModel):
    """Why one source did not answer the search.

    The reason is the one the source gave (a throttle, a broken
    request), so the UI can say what happened instead of pretending
    the source had nothing to offer.
    """

    source: str
    reason: str


class JobSearchMeta(BaseModel):
    """How the result was obtained, so the UI can be honest about it.

    ``source`` names the first source that answered; ``sources`` names
    every source that answered and how many postings each of them
    contributed, and ``failures`` names the sources that did not answer
    and why.
    """

    source: str
    cached: bool
    stale: bool
    count: int
    sources: list[JobSourceCount] = Field(default_factory=list)
    failures: list[JobSourceFailure] = Field(default_factory=list)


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


class SavedSearchCreateRequest(BaseModel):
    """Body of ``POST /api/jobs/saved-searches``."""

    name: str = Field(description="Name the user gave to the saved search")
    keywords: str = Field(description="Role or skills to search for")
    location: Optional[str] = Field(default=None, description="City, region or country")
    freshness_seconds: Optional[int] = Field(
        default=None, gt=0, description="Only postings published within this window"
    )
    language: LanguageFilter = Field(default="any", description="Posting language filter")
    modality: ModalityFilter = Field(default="any", description="Work modality filter")
    cv_id: Optional[str] = Field(
        default=None, description="CV the search was saved with (from POST /api/jobs/cv)"
    )
    alerts_enabled: bool = Field(
        default=True, description="Whether the new-vacancy alerts poll this search"
    )

    @field_validator("name")
    @classmethod
    def _reject_blank_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("name must not be blank")
        return stripped

    @field_validator("keywords")
    @classmethod
    def _reject_blank_keywords(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("keywords must not be blank")
        return stripped


class SavedSearchOut(BaseModel):
    """One saved search, as the API exposes it."""

    id: str
    name: str
    keywords: str
    location: Optional[str] = None
    freshness_seconds: Optional[int] = None
    language: str
    modality: str
    cv_id: Optional[str] = None
    created_at: Optional[datetime] = None
    last_polled_at: Optional[datetime] = None
    alerts_enabled: bool
    new_count: int = Field(
        default=0, description="Postings the last poll found that were not seen before"
    )


class SavedSearchListResponse(BaseModel):
    """Answer of ``GET /api/jobs/saved-searches``."""

    saved_searches: list[SavedSearchOut] = Field(default_factory=list)


class SavedSearchDeleteResponse(BaseModel):
    """Answer of ``DELETE /api/jobs/saved-searches/{id}``."""

    saved_search_id: str
    deleted: bool


class NewPostingOut(BaseModel):
    """A posting the alert found, in the reduced shape the alert exposes."""

    id: str
    title: str
    company: str
    location: str
    age_text: Optional[str] = None
    url: str


class SavedSearchNewResponse(BaseModel):
    """Answer of ``GET /api/jobs/saved-searches/{id}/new``."""

    saved_search_id: str
    new_postings: list[NewPostingOut] = Field(default_factory=list)
    count: int = 0


class SavedSearchPollResponse(SavedSearchNewResponse):
    """Answer of ``POST /api/jobs/saved-searches/{id}/poll``."""

    polled: bool = True
    next_poll_at: Optional[datetime] = None


__all__ = [
    "CvUploadResponse",
    "JobMatchOut",
    "JobMatchRequest",
    "JobPostingOut",
    "JobPrescoreOut",
    "JobSearchMeta",
    "JobSearchRequest",
    "JobSearchResponse",
    "JobSourceCount",
    "JobSourceFailure",
    "LanguageFilter",
    "ModalityFilter",
    "NewPostingOut",
    "SavedSearchCreateRequest",
    "SavedSearchDeleteResponse",
    "SavedSearchListResponse",
    "SavedSearchNewResponse",
    "SavedSearchOut",
    "SavedSearchPollResponse",
    "SortOrder",
]
