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
from domain.job_posting import JobPosting, JobSearchError, JobSearchThrottled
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


def _client(service: StubService) -> TestClient:
    app = FastAPI()
    app.include_router(build_jobs_router(service))
    return TestClient(app)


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
