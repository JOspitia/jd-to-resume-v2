# Provider and test templates

Templates for a new job-source provider. Copy, rename, and delete what does not apply. Every shape below matches an existing provider in `backend/adapters/jobs/`; read `references/provider-contract.md` before filling the gaps.

## 1. Provider file — `backend/adapters/jobs/<name>_provider.py`

```python
"""<Board> job provider.

<What the board publishes: which filters, which dates, which salary format.>
<What it does not publish, so those fields stay None.>
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Callable

from domain.job_posting import JobPosting, JobQuery, JobSearchError, JobSearchThrottled

#: Seconds a single HTTP request may take.
DEFAULT_TIMEOUT_SECONDS = 15.0
#: Seconds the whole search may take across all its requests.
DEFAULT_BUDGET_SECONDS = 20.0

_BASE_URL = "https://<board>/api/jobs"


class <Name>JobProvider:
    """Provider for <Board>."""

    #: Identifier of the source; copied into every JobPosting.source.
    provider_name = "<name>"

    #: Seconds a fetched page stays fresh. None uses the service default.
    cache_ttl_seconds: int | None = 1800

    #: Searches allowed per hour. None disables the cap.
    max_searches_per_hour: int | None = 10

    #: Detail fetches per search. 0 keeps detail out of list searches.
    detail_fetch_budget: int = 0

    def __init__(
        self,
        fetch: Callable[[str], str] | None = None,
        now: Callable[[], datetime] | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    ) -> None:
        # An injected fetch keeps every test offline.
        self._fetch_impl = fetch or self._http_fetch
        self._now = now or datetime.now
        self._sleep = sleep
        self._clock = clock
        self._timeout = timeout
        self._budget_seconds = budget_seconds

    # -- transport -------------------------------------------------------
    def _http_fetch(self, url: str) -> str:
        """Return the body of url. Adapt to the board's transport.

        Raise JobSearchThrottled for a quota answer and JobSearchError for
        anything else; never let a raw HTTP error escape.
        """
        raise NotImplementedError("inject fetch in tests, implement the transport here")

    # -- contract --------------------------------------------------------
    def search(self, query: JobQuery) -> list[JobPosting]:
        """Return the postings for query. An empty list means no results."""
        ...

    def get_detail(self, job_id: str) -> JobPosting | None:
        """Return the full posting, or None when the board has no such posting."""
        ...
```

Notes on the shape:

- `fetch` takes a full URL and returns the body as text; the provider builds the query string itself.
- `now` supplies the current time for `posted_at`; `clock` is the monotonic clock for the budget; `sleep` is the backoff hook.
- An API-key provider reads its key from the environment in `__init__` and raises `ValueError` when it is missing — but the factory must not build it without the key, so production never reaches that raise.
- Normalize into `JobPosting` and reuse `parse_relative_age`, `parse_cop_salary`, `normalize_contract`, and `resolve_freshness_bucket` from `backend/domain/`.
- Do not deduplicate: the service merges and dedups.

## 2. Test file — `backend/tests/test_<name>_provider.py`

```python
"""Offline tests for the <Board> provider."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from adapters.jobs.<name>_provider import <Name>JobProvider
from domain.job_posting import JobSearchError, JobSearchThrottled

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class RecordingFetch:
    """Fetch stub that answers with one body and records the URLs."""

    def __init__(self, body: str | None = None, error: Exception | None = None) -> None:
        self.body = body if body is not None else _fixture("<name>_jobs.json")
        self.error = error
        self.urls: list[str] = []

    @property
    def calls(self) -> int:
        return len(self.urls)

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        if self.error is not None:
            raise self.error
        return self.body


def _provider(fetch, **kwargs):
    return <Name>JobProvider(
        fetch=fetch,
        now=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
        **kwargs,
    )


def test_search_normalizes_postings():
    fetch = RecordingFetch()
    postings = _provider(fetch).search(_query())
    assert postings
    assert fetch.urls, "the provider must call the injected fetch"
    # assert the normalized fields here


def test_search_returns_empty_list_when_nothing_matches():
    fetch = RecordingFetch(body="[]")
    assert _provider(fetch).search(_query()) == []


def test_throttled_answer_raises_job_search_throttled():
    fetch = RecordingFetch(body='{"message": "quota exhausted"}')
    with pytest.raises(JobSearchThrottled):
        _provider(fetch).search(_query())


def test_server_error_raises_job_search_error():
    fetch = RecordingFetch(error=RuntimeError("500"))
    with pytest.raises(JobSearchError):
        _provider(fetch).search(_query())


def test_missing_fields_stay_none():
    fetch = RecordingFetch(body="{}")
    postings = _provider(fetch).search(_query())
    assert postings[0].posted_at is None
```

Required cases: happy path normalization, empty result, quota → `JobSearchThrottled`, server error → `JobSearchError`, transport error → `JobSearchError`, non-JSON body → `JobSearchError`, whole-word location matching, and missing data staying `None`.

## 3. Fixture

`backend/tests/fixtures/<name>_jobs.json` — a real captured response, trimmed to the fields the provider reads. Keep it small and stable; it is the provider's contract with the board.

## 4. Registration

`backend/adapters/jobs/factory.py`:

```python
#: Name of the <Board> source.
<NAME> = "<name>"

DEFAULT_PROVIDERS: tuple[str, ...] = (
    LINKEDIN_GUEST,
    COMPUTRABAJO,
    MAGNETO,
    GETONBOARD,
    BUSCOTRABAJO,
    <NAME>,          # add only when the board needs no key
)

    for name in (part.strip() for name in names):
        ...
        elif name == <NAME>:
            if os.getenv(<NAME>_API_KEY, "").strip():
                providers.append(<Name>JobProvider())
```

`backend/adapters/jobs/__init__.py`:

```python
from adapters.jobs.<name>_provider import <Name>JobProvider

__all__ = [..., "<Name>JobProvider"]
```

Add the env var to the README env table (`README.md:868-870`).

## 5. Commands

```powershell
python -m pytest -q backend/tests/test_<name>_provider.py backend/tests/test_job_search_factory.py
python -m pytest -q
```
