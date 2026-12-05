# Job-search feature templates

Copy, rename, and adapt.

## 1. Request model — `backend/schemas/job_models.py`

```python
"""HTTP payloads for the jobs feature."""
from __future__ import annotations

from pydantic import BaseModel, Field


class JobSearchRequest(BaseModel):
    """What the user asked for. Every field here is forwarded explicitly."""

    query: str = Field(min_length=1)
    location: str | None = None
    freshness_seconds: int | None = None
    start: int = 0
    limit: int = Field(default=25, ge=1, le=100)
    sort: str = "recent"  # "recent" | "match"
    cv_id: str | None = None  # required when sort == "match"
```

The router forwards each field explicitly; never spread the model into the service.

## 2. Router slice — `backend/routes/jobs_router.py`

```python
@router.post("/search")
@enforce_rate_limit(scope="jobs-search")
async def search(payload: JobSearchRequest) -> dict:
    """Search vacancies across the configured providers."""
    if payload.sort == "match" and not payload.cv_id:
        raise HTTPException(
            status_code=422,
            detail="sort='match' requires a cv_id: there is no CV to match against.",
        )
    try:
        result = await asyncio.to_thread(
            service.search,
            keywords=payload.query,
            location=payload.location,
            freshness_seconds=payload.freshness_seconds,
            start=payload.start,
            limit=payload.limit,
        )
    except (JobSearchThrottled, JobSearchError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return result
```

Rules that travel with the template: one scope per endpoint, `sort=match` requires a CV, a provider refusal is 503 with the real cause, and the response never pretends that "no vacancies" means "the provider failed".

## 3. Hook — `frontend/src/hooks/useJobSearch.ts`

```ts
export type JobsErrorKind = "invalid" | "throttled" | "failed";

export function useJobSearch() {
  const [state, setState] = useState<JobsState>({ status: "idle" });

  const run = useCallback(async (request: JobSearchRequest) => {
    setState({ status: "loading" });
    try {
      const data = await jobsApi.search(request);
      setState({ status: "ready", data });
    } catch (error) {
      const kind: JobsErrorKind =
        error.status === 422 ? "invalid" : error.status === 503 ? "throttled" : "failed";
      setState({ status: "error", kind, message: error.message });
    }
  }, []);

  return { state, run };
}
```

## 4. Service test stub — `backend/tests/test_job_search_service.py`

```python
"""Tests for the jobs search service. Providers are fakes."""
from __future__ import annotations

import pytest

from application.services.job_search_service import JobSearchService


class FakeProvider:
    """Provider that returns fixed postings and counts the calls."""

    def __init__(self, postings=None, error=None):
        self.postings = postings or []
        self.error = error
        self.calls = 0

    provider_name = "fake"

    def search(self, query):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return list(self.postings)

    def get_detail(self, job_id):
        return None


class FakeClock:
    """Monotonic clock that only moves when the test says so."""

    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_a_second_search_hits_the_cache():
    provider = FakeProvider(postings=[])
    service = JobSearchService([provider], clock=FakeClock())
    service.search(keywords="python")
    service.search(keywords="python")
    assert provider.calls == 1
```

## 5. Commands

```powershell
python -m pytest -q backend/tests/test_job_search_service.py backend/tests/test_jobs_router.py backend/tests/test_job_prescore.py backend/tests/test_job_alert_service.py backend/tests/test_saved_search_store.py
python -m pytest -q
```
