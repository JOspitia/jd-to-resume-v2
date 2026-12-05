"""
backend.routes.jobs_router
==========================

Job-search endpoints:

    * ``POST /api/jobs/search`` — search postings, filtered and ordered
    * ``GET  /api/jobs/{job_id}`` — full posting (description, criteria)
    * ``POST /api/jobs/cv`` — upload the CV the postings are matched against
    * ``POST /api/jobs/match`` — deep match of one posting against that CV
    * ``GET  /api/jobs/saved-searches`` — the saved searches and their new counts
    * ``POST /api/jobs/saved-searches`` — save the current search
    * ``DELETE /api/jobs/saved-searches/{id}`` — forget a saved search
    * ``POST /api/jobs/saved-searches/{id}/poll`` — poll one search now
    * ``GET  /api/jobs/saved-searches/{id}/new`` — what the last poll found

Each one is rate limited under its own scope: the search and the detail
cost a request to an external provider that throttles aggressively, and
the match costs an LLM call. A provider that refuses is reported as
``503`` with the real cause, never as an empty result: an empty list
would read as "there are no vacancies".

The new dependencies (CV store, match service, storage, parser, saved
search store, alerts service) are optional: when one is missing the
corresponding endpoint answers ``503`` ("not configured") instead of
the app failing to build.

Route order
-----------
The saved-searches routes are declared *before* ``/jobs/{job_id}``:
FastAPI matches the routes in declaration order, and ``/jobs/
saved-searches`` would otherwise be read as a job id.
"""

from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from application.rate_limit import enforce_rate_limit
from application.services.cv_text_store import CvTextStore
from application.services.job_alert_service import JobAlertService
from application.services.job_match_service import JobMatchService
from application.services.job_search_service import (
    SORT_MATCH,
    SORT_RECENT,
    JobSearchResult,
    JobSearchService,
)
from application.services.saved_search_store import SavedSearchStore
from domain.job_language import detect_posting_language
from domain.job_match import (
    CvNotFoundError,
    JobMatch,
    MatchResponseError,
    PostingNotFoundError,
)
from domain.job_modality import detect_modality
from domain.job_posting import JobPosting, JobSearchError, JobSearchThrottled
from domain.job_prescore import Prescore, extract_search_keywords_from_cv
from domain.job_saved_search import (
    JobAlertsDisabled,
    NewPosting,
    PollFloorNotElapsed,
    SavedSearch,
    SavedSearchNotFound,
)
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
    JobSourceCount,
    JobSourceFailure,
    NewPostingOut,
    SavedSearchCreateRequest,
    SavedSearchDeleteResponse,
    SavedSearchListResponse,
    SavedSearchNewResponse,
    SavedSearchOut,
    SavedSearchPollResponse,
)

#: Budget for the endpoints that only read local data.
#:
#: The global budget (``RATE_LIMIT_DEFAULT``, 5 per minute by default) is
#: calibrated for the endpoints that call the LLM or an external provider.
#: A read-only listing costs nothing, and in development React's
#: StrictMode runs every effect twice, so opening the Vacantes tab twice
#: used to exhaust the shared budget and show a rate-limit error for
#: something that had not spent anything.
_READ_ONLY_LIMIT = "60/minute"


def _to_out(
    posting: JobPosting,
    prescore: Prescore | None = None,
    scored_with_description: bool = False,
) -> JobPostingOut:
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
        scored_with_description=scored_with_description,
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
        postings.append(
            _to_out(posting, prescore, posting.id in result.scored_with_description)
        )
    return JobSearchResponse(
        postings=postings,
        meta=JobSearchMeta(
            source=result.source,
            cached=result.cached,
            stale=result.stale,
            count=len(postings),
            sources=[
                JobSourceCount(source=name, count=count) for name, count in result.sources
            ],
            failures=[
                JobSourceFailure(source=name, reason=reason)
                for name, reason in result.failures
            ],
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


def _to_saved_search_out(saved: SavedSearch, new_count: int = 0) -> SavedSearchOut:
    return SavedSearchOut(
        id=saved.id,
        name=saved.name,
        keywords=saved.keywords,
        location=saved.location,
        freshness_seconds=saved.freshness_seconds,
        language=saved.language,
        modality=saved.modality,
        cv_id=saved.cv_id,
        created_at=saved.created_at,
        last_polled_at=saved.last_polled_at,
        alerts_enabled=saved.alerts_enabled,
        new_count=new_count,
    )


def _to_new_posting_out(posting: NewPosting) -> NewPostingOut:
    return NewPostingOut(
        id=posting.id,
        title=posting.title,
        company=posting.company,
        location=posting.location,
        age_text=posting.age_text,
        url=posting.url,
    )


def _new_count(alert_service: JobAlertService | None, saved_search_id: str) -> int:
    """How many postings the last poll of the saved search found."""
    if alert_service is None:
        return 0
    try:
        return alert_service.new_count(saved_search_id)
    except SavedSearchNotFound:
        return 0


def build_jobs_router(
    service: JobSearchService,
    *,
    cv_store: CvTextStore | None = None,
    match_service: JobMatchService | None = None,
    storage: ResumeStorage | None = None,
    parser: ResumeParser | None = None,
    saved_search_store: SavedSearchStore | None = None,
    alert_service: JobAlertService | None = None,
) -> APIRouter:
    """Build the jobs router with the search service injected.

    The CV store, the match service, the storage, the parser, the saved
    search store and the alerts service are optional: a router built
    without them keeps answering the search and detail endpoints, and
    the endpoints that need a missing dependency answer ``503`` with a
    clear "not configured" detail.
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

        keywords = (payload.keywords or "").strip()
        if not keywords:
            if cv_text is None:
                raise HTTPException(
                    status_code=422,
                    detail="Escribí un cargo o subí tu CV para buscar.",
                )
            keywords = extract_search_keywords_from_cv(cv_text)
            if not keywords:
                raise HTTPException(
                    status_code=422,
                    detail="No pudimos extraer un cargo del CV; escribí un cargo o rol manualmente.",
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
        if payload.per_provider_limit is not None:
            search_kwargs["per_provider_limit"] = payload.per_provider_limit
        if payload.page_size is not None:
            search_kwargs["page_size"] = payload.page_size

        try:
            # The providers do blocking HTTP; keep the event loop free.
            result = await asyncio.to_thread(
                service.search,
                keywords,
                **search_kwargs,
            )
        except (JobSearchThrottled, JobSearchError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return _to_response(result)

    # -- The saved searches and their alerts -------------------------------
    #
    # Declared before ``/jobs/{job_id}`` on purpose: FastAPI matches the
    # routes in declaration order and ``/jobs/saved-searches`` would
    # otherwise be read as a job id.

    @router.get("/jobs/saved-searches", response_model=SavedSearchListResponse)
    async def list_saved_searches(request: Request):
        # Read-only: it only reads a local SQLite row, it never asks the
        # provider and never calls the LLM. It gets its own, generous
        # budget so opening the tab does not spend the rationing of the
        # endpoints that really cost something.
        await enforce_rate_limit(request, scope="jobs-saved-list", limit=_READ_ONLY_LIMIT)
        if saved_search_store is None:
            raise HTTPException(
                status_code=503,
                detail="The saved searches are not configured on this server.",
            )

        saved_searches = saved_search_store.list()
        return SavedSearchListResponse(
            saved_searches=[
                _to_saved_search_out(saved, _new_count(alert_service, saved.id))
                for saved in saved_searches
            ]
        )

    @router.post("/jobs/saved-searches", response_model=SavedSearchOut)
    async def create_saved_search(request: Request, payload: SavedSearchCreateRequest):
        await enforce_rate_limit(request, scope="jobs-saved-create")
        if saved_search_store is None:
            raise HTTPException(
                status_code=503,
                detail="The saved searches are not configured on this server.",
            )

        saved = saved_search_store.create(
            name=payload.name,
            keywords=payload.keywords,
            location=payload.location,
            freshness_seconds=payload.freshness_seconds,
            language=payload.language,
            modality=payload.modality,
            cv_id=payload.cv_id,
            alerts_enabled=payload.alerts_enabled,
        )
        return _to_saved_search_out(saved)

    @router.delete(
        "/jobs/saved-searches/{saved_search_id}", response_model=SavedSearchDeleteResponse
    )
    async def delete_saved_search(request: Request, saved_search_id: str):
        await enforce_rate_limit(request, scope="jobs-saved-delete")
        if saved_search_store is None:
            raise HTTPException(
                status_code=503,
                detail="The saved searches are not configured on this server.",
            )

        if not saved_search_store.delete(saved_search_id):
            raise HTTPException(
                status_code=404,
                detail=f"Saved search {saved_search_id!r} was not found.",
            )
        return SavedSearchDeleteResponse(saved_search_id=saved_search_id, deleted=True)

    @router.post(
        "/jobs/saved-searches/{saved_search_id}/poll", response_model=SavedSearchPollResponse
    )
    async def poll_saved_search(request: Request, saved_search_id: str):
        await enforce_rate_limit(request, scope="jobs-saved-poll")
        if alert_service is None:
            raise HTTPException(
                status_code=503,
                detail="The new-vacancy alerts are not configured on this server.",
            )

        try:
            # The providers do blocking HTTP; keep the event loop free.
            result = await asyncio.to_thread(alert_service.poll, saved_search_id)
        except PollFloorNotElapsed as exc:
            # The floor is a hard limit: the poll did not run and the
            # detail says when it may run again.
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except JobAlertsDisabled as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except SavedSearchNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (JobSearchThrottled, JobSearchError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        return SavedSearchPollResponse(
            saved_search_id=result.saved_search_id,
            new_postings=[_to_new_posting_out(posting) for posting in result.new_postings],
            count=result.count,
            polled=result.polled,
            next_poll_at=result.next_poll_at,
        )

    @router.get(
        "/jobs/saved-searches/{saved_search_id}/new", response_model=SavedSearchNewResponse
    )
    async def saved_search_new_postings(request: Request, saved_search_id: str):
        # Read-only as well: it reports what the last poll already found.
        await enforce_rate_limit(request, scope="jobs-saved-new", limit=_READ_ONLY_LIMIT)
        if alert_service is None:
            raise HTTPException(
                status_code=503,
                detail="The new-vacancy alerts are not configured on this server.",
            )

        try:
            # Reading the new postings is not a poll: the provider is
            # not asked again.
            postings = await asyncio.to_thread(alert_service.list_new, saved_search_id)
        except SavedSearchNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        return SavedSearchNewResponse(
            saved_search_id=saved_search_id,
            new_postings=[_to_new_posting_out(posting) for posting in postings],
            count=len(postings),
        )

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
