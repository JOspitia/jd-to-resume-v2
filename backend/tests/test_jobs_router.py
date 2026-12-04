"""
Tests for the jobs router contract: ``POST /api/jobs/search`` and
``GET /api/jobs/{job_id}``.

The service is stubbed; these tests pin the HTTP shape, the validation
errors, the failure mapping and the rate-limit scopes.
"""

from __future__ import annotations

import sys
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, ".")

from application.rate_limit import _RL_HITS
from application.services.job_search_service import JobSearchResult
from domain.job_match import (
    CvNotFoundError,
    JobMatch,
    MatchResponseError,
    PostingNotFoundError,
)
from domain.job_posting import JobPosting, JobSearchError, JobSearchThrottled
from domain.job_prescore import Prescore
from routes.jobs_router import build_jobs_router

POSTED_AT = datetime(2026, 12, 4, 11, 0, 0)


def _posting(job_id: str = "1", **overrides) -> JobPosting:
    fields = {
        "id": job_id,
        "title": "Senior Python Developer - Remote Work",
        "company": "Acme",
        "location": "Cali, Valle del Cauca",
        "url": f"https://example.test/{job_id}",
        "source": "linkedin_guest",
        "age_text": "Hace 1 hora",
        "posted_at": POSTED_AT,
    }
    fields.update(overrides)
    return JobPosting(**fields)


class StubService:
    def __init__(self, result: JobSearchResult | None = None, detail: JobPosting | None = None):
        self.result = result or JobSearchResult(postings=[], source="linkedin_guest", cached=False, stale=False)
        self.detail = detail
        self.search_error: Exception | None = None
        self.detail_error: Exception | None = None
        self.search_calls: list[dict] = []
        self.detail_calls: list[str] = []

    def search(self, keywords, **kwargs):
        self.search_calls.append({"keywords": keywords, **kwargs})
        if self.search_error is not None:
            raise self.search_error
        return self.result

    def get_detail(self, job_id: str):
        self.detail_calls.append(job_id)
        if self.detail_error is not None:
            raise self.detail_error
        return self.detail


@pytest.fixture(autouse=True)
def _disable_rate_limit(monkeypatch):
    monkeypatch.setenv("RATELIMIT_ENABLED", "0")
    _RL_HITS.clear()
    yield
    _RL_HITS.clear()


def _client(service: StubService, **dependencies) -> TestClient:
    app = FastAPI()
    app.include_router(build_jobs_router(service, **dependencies))
    return TestClient(app)


# ---------------------------------------------------------------------------
# Fakes for the optional dependencies (CV store, storage, parser, matcher).
# ---------------------------------------------------------------------------


class FakeCvStore:
    """In-memory stand-in for :class:`CvTextStore`."""

    def __init__(self, texts: dict[str, str] | None = None) -> None:
        self.texts = dict(texts or {})
        self.put_calls: list[str] = []

    def put(self, text: str) -> str:
        self.put_calls.append(text)
        cv_id = f"cv-{len(self.put_calls)}"
        self.texts[cv_id] = text
        return cv_id

    def get(self, cv_id: str) -> str | None:
        return self.texts.get(cv_id)


class FakeStorage:
    """Stand-in for the storage adapter: keeps the upload in memory."""

    def __init__(self, path: str = "upload_cv.pdf") -> None:
        self.path = path
        self.uploads: list[tuple[bytes, str]] = []

    def save_uploaded_pdf(self, content: bytes, original_filename: str) -> str:
        self.uploads.append((content, original_filename))
        return self.path


class FakeParser:
    """Stand-in for the PDF parser: returns a canned text."""

    def __init__(self, text: str = "") -> None:
        self.text = text
        self.paths: list[str] = []

    def extract_text(self, file_path: str) -> str:
        self.paths.append(file_path)
        return self.text


class FakeMatchService:
    """Stand-in for the deep-match service."""

    def __init__(self, match: JobMatch | None = None, error: Exception | None = None) -> None:
        self.match_result = match
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def match(self, cv_id: str, job_id: str) -> JobMatch:
        self.calls.append((cv_id, job_id))
        if self.error is not None:
            raise self.error
        assert self.match_result is not None
        return self.match_result


def _match(**overrides) -> JobMatch:
    fields = {
        "job_id": "4482189009",
        "score": 78,
        "summary": "Buen ajuste para backend Python.",
        "strengths": ("Python", "FastAPI"),
        "gaps": ("Docker",),
        "english_level_required": "b2",
        "recommendation": "Postular y destacar FastAPI.",
    }
    fields.update(overrides)
    return JobMatch(**fields)


# ---------------------------------------------------------------------------
# POST /api/jobs/search
# ---------------------------------------------------------------------------


def test_search_returns_postings_and_meta() -> None:
    service = StubService(
        result=JobSearchResult(
            postings=[_posting("1"), _posting("2")],
            source="linkedin_guest",
            cached=False,
            stale=False,
        )
    )
    response = _client(service).post("/api/jobs/search", json={"keywords": "dev"})

    assert response.status_code == 200
    body = response.json()
    assert body["meta"] == {"source": "linkedin_guest", "cached": False, "stale": False, "count": 2}
    assert [p["id"] for p in body["postings"]] == ["1", "2"]


def test_search_posting_exposes_derived_modality_and_language() -> None:
    service = StubService(result=JobSearchResult(postings=[_posting()], source="s", cached=False, stale=False))
    posting = _client(service).post("/api/jobs/search", json={"keywords": "dev"}).json()["postings"][0]

    assert posting["modality"] == "remote"
    assert posting["language"] == "en"
    assert posting["posted_at"] == "2026-12-04T11:00:00"
    assert posting["age_text"] == "Hace 1 hora"
    assert posting["url"] == "https://example.test/1"


def test_search_posting_keeps_unknown_date_as_null() -> None:
    service = StubService(
        result=JobSearchResult(
            postings=[_posting(posted_at=None, age_text=None)], source="s", cached=False, stale=False
        )
    )
    posting = _client(service).post("/api/jobs/search", json={"keywords": "dev"}).json()["postings"][0]

    assert posting["posted_at"] is None
    assert posting["age_text"] is None


def test_search_forwards_every_filter_to_the_service() -> None:
    service = StubService()
    _client(service).post(
        "/api/jobs/search",
        json={
            "keywords": "desarrollador de software",
            "location": "Cali, Valle del Cauca",
            "freshness_seconds": 3600,
            "start": 10,
            "language": "es",
            "modality": "remote",
        },
    )

    assert service.search_calls == [
        {
            "keywords": "desarrollador de software",
            "location": "Cali, Valle del Cauca",
            "freshness_seconds": 3600,
            "start": 10,
            "language": "es",
            "modality": "remote",
        }
    ]


def test_search_defaults_are_forwarded() -> None:
    service = StubService()
    _client(service).post("/api/jobs/search", json={"keywords": "dev"})

    assert service.search_calls == [
        {
            "keywords": "dev",
            "location": None,
            "freshness_seconds": None,
            "start": 0,
            "language": "any",
            "modality": "any",
        }
    ]


@pytest.mark.parametrize("keywords", ["", "   ", "\t\n"])
def test_search_rejects_blank_keywords(keywords: str) -> None:
    response = _client(StubService()).post("/api/jobs/search", json={"keywords": keywords})

    assert response.status_code == 422


def test_search_rejects_missing_keywords() -> None:
    assert _client(StubService()).post("/api/jobs/search", json={}).status_code == 422


@pytest.mark.parametrize("language", ["fr", "ES", ""])
def test_search_rejects_unknown_language(language: str) -> None:
    response = _client(StubService()).post("/api/jobs/search", json={"keywords": "dev", "language": language})

    assert response.status_code == 422


@pytest.mark.parametrize("modality", ["office", "REMOTE", ""])
def test_search_rejects_unknown_modality(modality: str) -> None:
    response = _client(StubService()).post("/api/jobs/search", json={"keywords": "dev", "modality": modality})

    assert response.status_code == 422


@pytest.mark.parametrize("freshness", [0, -1])
def test_search_rejects_non_positive_freshness(freshness: int) -> None:
    response = _client(StubService()).post(
        "/api/jobs/search", json={"keywords": "dev", "freshness_seconds": freshness}
    )

    assert response.status_code == 422


def test_search_rejects_negative_start() -> None:
    response = _client(StubService()).post("/api/jobs/search", json={"keywords": "dev", "start": -1})

    assert response.status_code == 422


def test_search_maps_throttling_to_503() -> None:
    service = StubService()
    service.search_error = JobSearchThrottled("LinkedIn throttled the request (HTTP 429).")

    response = _client(service).post("/api/jobs/search", json={"keywords": "dev"})

    assert response.status_code == 503
    assert "429" in response.json()["detail"]


def test_search_maps_provider_failure_to_503() -> None:
    service = StubService()
    service.search_error = JobSearchError("LinkedIn request failed: sin red")

    response = _client(service).post("/api/jobs/search", json={"keywords": "dev"})

    assert response.status_code == 503
    assert "sin red" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}
# ---------------------------------------------------------------------------


def test_detail_returns_the_full_posting() -> None:
    service = StubService(
        detail=_posting(
            "4482189009",
            description="About Acme\nWe build things.",
            criteria={"Nivel de antigüedad": "Intermedio"},
            applicants_text="Sé de los primeros 25 solicitantes",
        )
    )
    response = _client(service).get("/api/jobs/4482189009")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "4482189009"
    assert body["description"] == "About Acme\nWe build things."
    assert body["criteria"] == {"Nivel de antigüedad": "Intermedio"}
    assert body["applicants_text"] == "Sé de los primeros 25 solicitantes"
    assert body["modality"] == "remote"
    assert service.detail_calls == ["4482189009"]


def test_detail_returns_404_when_unknown() -> None:
    assert _client(StubService(detail=None)).get("/api/jobs/404").status_code == 404


def test_detail_maps_throttling_to_503() -> None:
    service = StubService()
    service.detail_error = JobSearchThrottled("HTTP 429")

    assert _client(service).get("/api/jobs/1").status_code == 503


# ---------------------------------------------------------------------------
# Rate limiting.
# ---------------------------------------------------------------------------


def test_search_is_rate_limited_per_scope(monkeypatch) -> None:
    monkeypatch.setenv("RATELIMIT_ENABLED", "1")
    monkeypatch.setenv("RATE_LIMIT_DEFAULT", "1/minute")
    service = StubService(detail=_posting("1"))
    client = _client(service)

    assert client.post("/api/jobs/search", json={"keywords": "dev"}).status_code == 200
    assert client.post("/api/jobs/search", json={"keywords": "dev"}).status_code == 429
    # The detail endpoint has its own budget and is still usable.
    assert client.get("/api/jobs/1").status_code == 200


# ---------------------------------------------------------------------------
# POST /api/jobs/search with a CV (pre-score + ordering).
# ---------------------------------------------------------------------------


def test_search_with_a_cv_id_forwards_the_cv_text_to_the_service() -> None:
    service = StubService()
    store = FakeCvStore({"cv-1": "Desarrollador Python con FastAPI"})

    response = _client(service, cv_store=store).post(
        "/api/jobs/search", json={"keywords": "dev", "cv_id": "cv-1"}
    )

    assert response.status_code == 200
    assert service.search_calls[0]["cv_text"] == "Desarrollador Python con FastAPI"


def test_search_with_an_unknown_cv_id_returns_404() -> None:
    client = _client(StubService(), cv_store=FakeCvStore({}))

    response = client.post("/api/jobs/search", json={"keywords": "dev", "cv_id": "no-existe"})

    assert response.status_code == 404
    assert "no-existe" in response.json()["detail"]


def test_search_by_match_requires_a_cv_id() -> None:
    response = _client(StubService()).post("/api/jobs/search", json={"keywords": "dev", "sort": "match"})

    assert response.status_code == 422


def test_search_by_match_forwards_the_sort_to_the_service() -> None:
    service = StubService()
    store = FakeCvStore({"cv-1": "Python"})

    response = _client(service, cv_store=store).post(
        "/api/jobs/search", json={"keywords": "dev", "cv_id": "cv-1", "sort": "match"}
    )

    assert response.status_code == 200
    assert service.search_calls[0]["sort"] == "match"
    assert service.search_calls[0]["cv_text"] == "Python"


def test_search_rejects_an_unknown_sort() -> None:
    response = _client(StubService()).post("/api/jobs/search", json={"keywords": "dev", "sort": "relevance"})

    assert response.status_code == 422


def test_search_without_a_cv_leaves_the_prescore_null() -> None:
    service = StubService(result=JobSearchResult(postings=[_posting()], source="s", cached=False, stale=False))

    posting = _client(service).post("/api/jobs/search", json={"keywords": "dev"}).json()["postings"][0]

    assert posting["prescore"] is None


def test_search_with_a_cv_exposes_the_prescore_of_each_posting() -> None:
    prescore = Prescore(score=100, matched_keywords=("python",), missing_keywords=("django",))
    service = StubService(
        result=JobSearchResult(
            postings=[_posting("1")],
            source="s",
            cached=False,
            stale=False,
            prescores=(prescore,),
        )
    )
    store = FakeCvStore({"cv-1": "Python"})

    posting = (
        _client(service, cv_store=store)
        .post("/api/jobs/search", json={"keywords": "dev", "cv_id": "cv-1"})
        .json()["postings"][0]
    )

    assert posting["prescore"] == {
        "score": 100,
        "matched_keywords": ["python"],
        "missing_keywords": ["django"],
    }


def test_search_with_a_cv_id_and_no_cv_store_is_not_configured() -> None:
    response = _client(StubService()).post("/api/jobs/search", json={"keywords": "dev", "cv_id": "cv-1"})

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


# ---------------------------------------------------------------------------
# POST /api/jobs/cv
# ---------------------------------------------------------------------------


def test_cv_upload_returns_the_id_the_size_and_the_language() -> None:
    text = "Desarrollador Python con 5 años de experiencia en PostgreSQL."
    store = FakeCvStore()
    storage = FakeStorage()
    parser = FakeParser(text)

    response = _client(StubService(), cv_store=store, storage=storage, parser=parser).post(
        "/api/jobs/cv", files={"file": ("cv.pdf", b"%PDF-1.4 fake", "application/pdf")}
    )

    assert response.status_code == 200
    assert response.json() == {"cv_id": "cv-1", "characters": len(text), "language": "es"}
    assert store.put_calls == [text]
    assert storage.uploads == [(b"%PDF-1.4 fake", "cv.pdf")]
    assert parser.paths == ["upload_cv.pdf"]


def test_cv_upload_with_empty_text_returns_422() -> None:
    client = _client(
        StubService(), cv_store=FakeCvStore(), storage=FakeStorage(), parser=FakeParser("   \n ")
    )

    response = client.post("/api/jobs/cv", files={"file": ("cv.pdf", b"%PDF", "application/pdf")})

    assert response.status_code == 422
    assert "text" in response.json()["detail"].lower()


def test_cv_upload_without_the_storage_and_the_parser_is_not_configured() -> None:
    response = _client(StubService()).post(
        "/api/jobs/cv", files={"file": ("cv.pdf", b"%PDF", "application/pdf")}
    )

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


def test_cv_upload_without_the_cv_store_is_not_configured() -> None:
    response = _client(StubService(), storage=FakeStorage(), parser=FakeParser("texto")).post(
        "/api/jobs/cv", files={"file": ("cv.pdf", b"%PDF", "application/pdf")}
    )

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


# ---------------------------------------------------------------------------
# POST /api/jobs/match
# ---------------------------------------------------------------------------


def test_match_returns_the_match_payload() -> None:
    matcher = FakeMatchService(match=_match())

    response = _client(StubService(), match_service=matcher).post(
        "/api/jobs/match", json={"cv_id": "cv-1", "job_id": "4482189009"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "job_id": "4482189009",
        "score": 78,
        "summary": "Buen ajuste para backend Python.",
        "strengths": ["Python", "FastAPI"],
        "gaps": ["Docker"],
        "english_level_required": "b2",
        "recommendation": "Postular y destacar FastAPI.",
    }
    assert matcher.calls == [("cv-1", "4482189009")]


def test_match_requires_a_cv_id_and_a_job_id() -> None:
    client = _client(StubService(), match_service=FakeMatchService(match=_match()))

    assert client.post("/api/jobs/match", json={"job_id": "1"}).status_code == 422
    assert client.post("/api/jobs/match", json={"cv_id": "cv-1"}).status_code == 422


@pytest.mark.parametrize(
    "error",
    [CvNotFoundError("CV desconocido"), PostingNotFoundError("Vacante desconocida")],
)
def test_match_maps_missing_pieces_to_404(error: Exception) -> None:
    matcher = FakeMatchService(error=error)

    response = _client(StubService(), match_service=matcher).post(
        "/api/jobs/match", json={"cv_id": "cv-1", "job_id": "1"}
    )

    assert response.status_code == 404


@pytest.mark.parametrize("error", [JobSearchError("sin red"), JobSearchThrottled("HTTP 429")])
def test_match_maps_provider_failures_to_503(error: Exception) -> None:
    matcher = FakeMatchService(error=error)

    response = _client(StubService(), match_service=matcher).post(
        "/api/jobs/match", json={"cv_id": "cv-1", "job_id": "1"}
    )

    assert response.status_code == 503
    assert str(error) in response.json()["detail"]


def test_match_maps_an_unusable_llm_answer_to_502() -> None:
    matcher = FakeMatchService(error=MatchResponseError("respuesta inválida"))

    response = _client(StubService(), match_service=matcher).post(
        "/api/jobs/match", json={"cv_id": "cv-1", "job_id": "1"}
    )

    assert response.status_code == 502
    assert "respuesta inválida" in response.json()["detail"]


def test_match_maps_an_unexpected_llm_failure_to_502() -> None:
    matcher = FakeMatchService(error=RuntimeError("proveedor caído"))

    response = _client(StubService(), match_service=matcher).post(
        "/api/jobs/match", json={"cv_id": "cv-1", "job_id": "1"}
    )

    assert response.status_code == 502


def test_match_without_the_match_service_is_not_configured() -> None:
    response = _client(StubService()).post("/api/jobs/match", json={"cv_id": "cv-1", "job_id": "1"})

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


# ---------------------------------------------------------------------------
# Rate limiting of the new endpoints.
# ---------------------------------------------------------------------------


def test_each_new_endpoint_has_its_own_rate_limit_scope(monkeypatch) -> None:
    monkeypatch.setenv("RATELIMIT_ENABLED", "1")
    monkeypatch.setenv("RATE_LIMIT_DEFAULT", "1/minute")
    client = _client(
        StubService(),
        cv_store=FakeCvStore(),
        storage=FakeStorage(),
        parser=FakeParser("CV de prueba"),
        match_service=FakeMatchService(match=_match()),
    )

    assert client.post("/api/jobs/cv", files={"file": ("cv.pdf", b"%PDF", "application/pdf")}).status_code == 200
    assert client.post("/api/jobs/cv", files={"file": ("cv.pdf", b"%PDF", "application/pdf")}).status_code == 429
    # The match endpoint has its own budget and is still usable.
    assert client.post("/api/jobs/match", json={"cv_id": "cv-1", "job_id": "1"}).status_code == 200
    assert client.post("/api/jobs/match", json={"cv_id": "cv-1", "job_id": "1"}).status_code == 429
    # And so has the search endpoint.
    assert client.post("/api/jobs/search", json={"keywords": "dev"}).status_code == 200
