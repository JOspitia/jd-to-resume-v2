"""Tests for SQLite job cache, paginated load-more from cache, CV-only search,
title-only prescore fallback, and undated-by-match recency sorting.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.services.cv_text_store import CvTextStore
from application.services.job_cache_store import JobCacheStore
from application.services.job_search_service import JobSearchService
from domain.job_posting import JobPosting, JobQuery
from domain.job_prescore import extract_search_keywords_from_cv, prescore_title
from routes.jobs_router import build_jobs_router


class _CountingProvider:
    def __init__(self, postings: list[JobPosting], name: str = "mock") -> None:
        self.provider_name = name
        self._postings = postings
        self.calls: list[JobQuery] = []

    def search(self, query: JobQuery) -> list[JobPosting]:
        self.calls.append(query)
        return self._postings[query.start :]

    def get_detail(self, job_id: str) -> JobPosting | None:
        return next((p for p in self._postings if p.id == job_id), None)


def _posting(
    job_id: str,
    title: str = "Desarrollador de Software",
    posted_at: datetime | None = None,
    description: str | None = None,
) -> JobPosting:
    return JobPosting(
        id=job_id,
        title=title,
        company="Acme",
        location="Bogotá",
        url=f"https://example.com/jobs/{job_id}",
        source="mock",
        posted_at=posted_at,
        description=description,
    )


def test_sqlite_cache_persists_across_service_restarts(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    postings = [_posting(str(i)) for i in range(45)]
    provider1 = _CountingProvider(postings)
    store1 = JobCacheStore(db_path)
    svc1 = JobSearchService([provider1], cache_ttl_seconds=3600, cache_store=store1)

    first = svc1.search("desarrollador", per_provider_limit=50, page_size=20)
    assert len(first.postings) == 20
    assert len(provider1.calls) == 1

    # Simulate a backend restart with a fresh service and store on the same DB.
    provider2 = _CountingProvider(postings)
    store2 = JobCacheStore(db_path)
    svc2 = JobSearchService([provider2], cache_ttl_seconds=3600, cache_store=store2)

    second = svc2.search("desarrollador", per_provider_limit=50, page_size=20)
    assert len(second.postings) == 20
    assert second.cached is True
    assert len(provider2.calls) == 0


def test_load_more_slices_from_cached_pool_without_extra_requests() -> None:
    postings = [_posting(str(i)) for i in range(50)]
    provider = _CountingProvider(postings)
    svc = JobSearchService([provider], cache_ttl_seconds=3600)

    page1 = svc.search("desarrollador", per_provider_limit=50, page_size=20)
    page2 = svc.search("desarrollador", start=20, per_provider_limit=50, page_size=20)
    page3 = svc.search("desarrollador", start=40, per_provider_limit=50, page_size=20)

    assert len(page1.postings) == 20
    assert len(page2.postings) == 40
    assert len(page3.postings) == 50
    assert len(provider.calls) == 1


def test_undated_postings_sort_by_match_after_dated_postings() -> None:
    now = datetime(2026, 12, 5, 12, 0, 0)
    cv = "Desarrollador de Software Senior. Experiencia en Python, FastAPI, React."

    dated_old = _posting("dated-old", "Otro rol", posted_at=now - timedelta(days=2))
    dated_new = _posting("dated-new", "Otro rol", posted_at=now - timedelta(hours=1))
    undated_low = _posting("undated-low", "Contador Junior", posted_at=None)
    undated_high = _posting(
        "undated-high",
        "Desarrollador Python FastAPI",
        posted_at=None,
        description="Buscamos desarrollador Python y FastAPI.",
    )

    provider = _CountingProvider([undated_low, dated_old, undated_high, dated_new])
    svc = JobSearchService([provider], now=lambda: now)

    result = svc.search("desarrollador", cv_text=cv, sort="recent")
    assert [p.id for p in result.postings] == [
        "dated-new",
        "dated-old",
        "undated-high",
        "undated-low",
    ]


def test_prescore_with_query_keywords_avoids_zero_on_matching_title() -> None:
    cv = "Ingeniero de Software Backend. Python, Django, SQL."
    result = prescore_title(
        "Desarrollador Backend",
        cv,
        query_keywords="desarrollador software",
    )
    assert result.score >= 40


def test_extract_search_keywords_from_cv() -> None:
    cv = "Juan Perez\nDesarrollador de Software Fullstack\nPython, React, PostgreSQL"
    keywords = extract_search_keywords_from_cv(cv)
    assert "desarrollador" in keywords.lower()
    assert "python" in keywords.lower()


def test_search_endpoint_allows_cv_only_search_without_keywords() -> None:
    postings = [_posting("1", "Desarrollador Python", description="Python y FastAPI")]
    provider = _CountingProvider(postings)
    svc = JobSearchService([provider])
    cv_store = CvTextStore()
    cv_id = cv_store.put("Desarrollador de Software Python FastAPI")

    app = FastAPI()
    app.include_router(build_jobs_router(svc, cv_store=cv_store))
    client = TestClient(app)

    resp = client.post("/api/jobs/search", json={"cv_id": cv_id, "per_provider_limit": 25})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["postings"]) == 1
    assert body["postings"][0]["prescore"]["score"] > 0
