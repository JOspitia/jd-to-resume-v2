"""
backend.routes.jobs_router
==========================

Job-search endpoints:

    * ``POST /api/jobs/search``   — search postings, filtered and ordered
    * ``GET  /api/jobs/{job_id}`` — full posting (description, criteria)

Both are rate limited under their own scope because each one costs a
request to an external provider that throttles aggressively. A provider
that refuses is reported as ``503`` with the real cause, never as an
empty result: an empty list would read as "there are no vacancies".
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from application.rate_limit import enforce_rate_limit
from application.services.job_search_service import JobSearchResult, JobSearchService
from domain.job_language import detect_posting_language
from domain.job_modality import detect_modality
from domain.job_posting import JobPosting, JobSearchError, JobSearchThrottled
from schemas.job_models import (
    JobPostingOut,
    JobSearchMeta,
    JobSearchRequest,
    JobSearchResponse,
)


def _to_out(posting: JobPosting) -> JobPostingOut:
    return JobPostingOut(
        id=posting.id,
        title=posting.title,
        company=posting.company,
        location=posting.location,
        url=posting.url,
        source=posting.source,
        age_text=posting.age_text,
        posted_at=posting.posted_at,
        modality=detect_modality(
            title=posting.title,
            location=posting.location,
            description=posting.description,
            criteria=posting.criteria,
        ),
        language=detect_posting_language(posting.title, posting.description),
        description=posting.description,
        criteria=dict(posting.criteria),
        applicants_text=posting.applicants_text,
    )


def _to_response(result: JobSearchResult) -> JobSearchResponse:
    postings = [_to_out(posting) for posting in result.postings]
    return JobSearchResponse(
        postings=postings,
        meta=JobSearchMeta(
            source=result.source,
            cached=result.cached,
            stale=result.stale,
            count=len(postings),
        ),
    )


def build_jobs_router(service: JobSearchService) -> APIRouter:
    """Build the jobs router with the search service injected."""

    router = APIRouter(prefix="/api", tags=["jobs"])

    @router.post("/jobs/search", response_model=JobSearchResponse)
    async def search_jobs(request: Request, payload: JobSearchRequest):
        await enforce_rate_limit(request, scope="jobs-search")
        try:
            # The providers do blocking HTTP; keep the event loop free.
            result = await asyncio.to_thread(
                service.search,
                payload.keywords,
                location=payload.location,
                freshness_seconds=payload.freshness_seconds,
                start=payload.start,
                language=payload.language,
                modality=payload.modality,
            )
        except (JobSearchThrottled, JobSearchError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return _to_response(result)

    @router.get("/jobs/{job_id}", response_model=JobPostingOut)
    async def get_job(request: Request, job_id: str):
        await enforce_rate_limit(request, scope="jobs-detail")
        try:
            posting = await asyncio.to_thread(service.get_detail, job_id)
        except (JobSearchThrottled, JobSearchError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if posting is None:
            raise HTTPException(status_code=404, detail=f"Job posting {job_id!r} was not found.")
        return _to_out(posting)

    return router


__all__ = ["build_jobs_router"]
