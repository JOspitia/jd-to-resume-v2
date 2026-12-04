"""
backend.routes.jobs_router
==========================

Job-search endpoints:

    * ``POST /api/jobs/search`` — search postings, filtered and ordered
    * ``GET  /api/jobs/{job_id}`` — full posting (description, criteria)
    * ``POST /api/jobs/cv`` — upload the CV the postings are matched against
    * ``POST /api/jobs/match`` — deep match of one posting against that CV

Each one is rate limited under its own scope: the search and the detail
cost a request to an external provider that throttles aggressively, and
the match costs an LLM call. A provider that refuses is reported as
``503`` with the real cause, never as an empty result: an empty list
would read as "there are no vacancies".

The new dependencies (CV store, match service, storage, parser) are
optional: when one is missing the corresponding endpoint answers ``503``
("not configured") instead of the app failing to build.
"""

from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from application.rate_limit import enforce_rate_limit
from application.services.cv_text_store import CvTextStore
from application.services.job_match_service import JobMatchService
from application.services.job_search_service import (
    SORT_MATCH,
    SORT_RECENT,
    JobSearchResult,
    JobSearchService,
)
from domain.job_language import detect_posting_language
from domain.job_match import (
    CvNotFoundError,
    JobMatch,
    MatchResponseError,
    PostingNotFoundError,
)
from domain.job_modality import detect_modality
from domain.job_posting import JobPosting, JobSearchError, JobSearchThrottled
from domain.job_prescore import Prescore
from language import detect_language
from ports.resume_parser import ResumeParser
from ports.resume_storage import ResumeStorage
from schemas.job_models import (
    CvUploadResponse,
    JobMatchOut,
    JobMatchRequest,
    JobPostingOut,
    JobPrescoreOut,
    JobSearchMeta,
    JobSearchRequest,
    JobSearchResponse,
)


def _to_out(posting: JobPosting, prescore: Prescore | None = None) -> JobPostingOut:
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
        prescore=(
            JobPrescoreOut(
                score=prescore.score,
                matched_keywords=list(prescore.matched_keywords),
                missing_keywords=list(prescore.missing_keywords),
            )
            if prescore is not None
            else None
        ),
    )


def _to_response(result: JobSearchResult) -> JobSearchResponse:
    postings = []
    for index, posting in enumerate(result.postings):
        prescore = result.prescores[index] if index < len(result.prescores) else None
        postings.append(_to_out(posting, prescore))
    return JobSearchResponse(
        postings=postings,
        meta=JobSearchMeta(
            source=result.source,
            cached=result.cached,
            stale=result.stale,
            count=len(postings),
        ),
    )


def _to_match_out(match: JobMatch) -> JobMatchOut:
    return JobMatchOut(
        job_id=match.job_id,
        score=match.score,
        summary=match.summary,
        strengths=list(match.strengths),
        gaps=list(match.gaps),
        english_level_required=match.english_level_required,
        recommendation=match.recommendation,
    )


def _remove_upload(path: str) -> None:
    """Drop the persisted upload: the CV must not linger on disk."""
    try:
        os.unlink(path)
    except OSError:
        pass


def build_jobs_router(
    service: JobSearchService,
    *,
    cv_store: CvTextStore | None = None,
    match_service: JobMatchService | None = None,
    storage: ResumeStorage | None = None,
    parser: ResumeParser | None = None,
) -> APIRouter:
    """Build the jobs router with the search service injected.

    The CV store, the match service, the storage and the parser are
    optional: a router built without them keeps answering the search and
    detail endpoints, and the endpoints that need a missing dependency
    answer ``503`` with a clear "not configured" detail.
    """

    router = APIRouter(prefix="/api", tags=["jobs"])

    @router.post("/jobs/search", response_model=JobSearchResponse)
    async def search_jobs(request: Request, payload: JobSearchRequest):
        await enforce_rate_limit(request, scope="jobs-search")

        cv_text: str | None = None
        if payload.cv_id:
            if cv_store is None:
                raise HTTPException(
                    status_code=503,
                    detail="Matching against a CV is not configured on this server.",
                )
            cv_text = cv_store.get(payload.cv_id)
            if cv_text is None:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"CV {payload.cv_id!r} is unknown or expired; "
                        "upload the CV again through POST /api/jobs/cv."
                    ),
                )
        if payload.sort == SORT_MATCH and cv_text is None:
            raise HTTPException(
                status_code=422,
                detail="sort='match' requires a cv_id: there is no CV to match against.",
            )

        # Only what the request actually asked for is forwarded: the
        # service defaults are the router defaults, so an unchanged
        # request keeps the very same call it made before.
        search_kwargs: dict[str, object] = {
            "location": payload.location,
            "freshness_seconds": payload.freshness_seconds,
            "start": payload.start,
            "language": payload.language,
            "modality": payload.modality,
        }
        if cv_text is not None:
            search_kwargs["cv_text"] = cv_text
        if payload.sort != SORT_RECENT:
            search_kwargs["sort"] = payload.sort

        try:
            # The providers do blocking HTTP; keep the event loop free.
            result = await asyncio.to_thread(
                service.search,
                payload.keywords,
                **search_kwargs,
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

    @router.post("/jobs/cv", response_model=CvUploadResponse)
    async def upload_cv(request: Request, file: UploadFile = File(...)):
        await enforce_rate_limit(request, scope="jobs-cv")
        if cv_store is None or storage is None or parser is None:
            raise HTTPException(
                status_code=503,
                detail="Uploading a CV for matching is not configured on this server.",
            )

        content = await file.read()
        path = storage.save_uploaded_pdf(content, file.filename or "cv.pdf")
        try:
            text = parser.extract_text(path)
        except Exception as exc:  # noqa: BLE001 — the upload is the user's input
            raise HTTPException(
                status_code=422,
                detail=f"The uploaded file could not be read as a PDF: {exc}",
            ) from exc
        finally:
            _remove_upload(path)

        if not text or not text.strip():
            raise HTTPException(
                status_code=422,
                detail=(
                    "The uploaded CV has no extractable text; upload a readable PDF "
                    "with selectable text."
                ),
            )

        cv_id = cv_store.put(text)
        return CvUploadResponse(
            cv_id=cv_id,
            characters=len(text),
            language=detect_language(text),
        )

    @router.post("/jobs/match", response_model=JobMatchOut)
    async def match_job(request: Request, payload: JobMatchRequest):
        await enforce_rate_limit(request, scope="jobs-match")
        if match_service is None:
            raise HTTPException(
                status_code=503,
                detail="The vacancy match is not configured on this server.",
            )

        try:
            match = await match_service.match(payload.cv_id, payload.job_id)
        except (CvNotFoundError, PostingNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except JobSearchError as exc:
            # Includes JobSearchThrottled: the provider refused.
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except MatchResponseError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 — the LLM call failed
            raise HTTPException(
                status_code=502,
                detail=f"The match could not be computed: {exc}",
            ) from exc
        return _to_match_out(match)

    return router


__all__ = ["build_jobs_router"]
