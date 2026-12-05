"""
backend.application.services.job_cache_store
==========================================

SQLite-backed cache for job-search provider pages and posting details.

Keeping pages and details on disk prevents repeated searches, "Cargar más"
clicks, and server restarts from re-hitting external job boards.
"""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Sequence

from domain.job_posting import JobPosting


def _serialize_posting(posting: JobPosting) -> dict[str, object]:
    return {
        "id": posting.id,
        "title": posting.title,
        "company": posting.company,
        "location": posting.location,
        "url": posting.url,
        "source": posting.source,
        "age_text": posting.age_text,
        "posted_at": posting.posted_at.isoformat() if posting.posted_at else None,
        "description": posting.description,
        "criteria": dict(posting.criteria),
        "applicants_text": posting.applicants_text,
    }


def _deserialize_posting(raw: dict[str, object]) -> JobPosting:
    posted_at_raw = raw.get("posted_at")
    posted_at = (
        datetime.fromisoformat(str(posted_at_raw)) if posted_at_raw else None
    )
    criteria_raw = raw.get("criteria")
    criteria = (
        {str(k): str(v) for k, v in criteria_raw.items()}
        if isinstance(criteria_raw, dict)
        else {}
    )
    return JobPosting(
        id=str(raw["id"]),
        title=str(raw["title"]),
        company=str(raw["company"]),
        location=str(raw["location"]),
        url=str(raw["url"]),
        source=str(raw["source"]),
        age_text=str(raw["age_text"]) if raw.get("age_text") is not None else None,
        posted_at=posted_at,
        description=(
            str(raw["description"]) if raw.get("description") is not None else None
        ),
        criteria=criteria,
        applicants_text=(
            str(raw["applicants_text"])
            if raw.get("applicants_text") is not None
            else None
        ),
    )


class JobCacheStore:
    """Persistent SQLite cache for provider pages and posting details."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        if str(self._db_path) != ":memory:":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self._db_path))

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS job_page_cache (
                    cache_key TEXT PRIMARY KEY,
                    stored_at REAL NOT NULL,
                    postings_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS job_detail_cache (
                    job_id TEXT PRIMARY KEY,
                    stored_at REAL NOT NULL,
                    posting_json TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _encode_page_key(
        key: tuple[str, str, str | None, int | None, int],
    ) -> str:
        provider, keywords, location, freshness_seconds, offset = key
        return json.dumps(
            [
                provider,
                keywords.strip().lower(),
                location.strip().lower() if location else None,
                freshness_seconds,
                offset,
            ],
            ensure_ascii=False,
        )

    def get_page(
        self,
        key: tuple[str, str, str | None, int | None, int],
        max_age_seconds: float,
        *,
        now: float | None = None,
    ) -> list[JobPosting] | None:
        """Return cached postings for ``key`` if still within ``max_age_seconds``."""
        encoded = self._encode_page_key(key)
        current = time.time() if now is None else now
        with self._connect() as conn:
            row = conn.execute(
                "SELECT stored_at, postings_json FROM job_page_cache WHERE cache_key = ?",
                (encoded,),
            ).fetchone()
        if row is None:
            return None
        stored_at, payload = float(row[0]), str(row[1])
        if (current - stored_at) >= max_age_seconds:
            return None
        items = json.loads(payload)
        return [_deserialize_posting(item) for item in items]

    def put_page(
        self,
        key: tuple[str, str, str | None, int | None, int],
        postings: Sequence[JobPosting],
        *,
        now: float | None = None,
    ) -> None:
        """Persist ``postings`` for ``key``."""
        encoded = self._encode_page_key(key)
        current = time.time() if now is None else now
        payload = json.dumps(
            [_serialize_posting(p) for p in postings],
            ensure_ascii=False,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO job_page_cache (cache_key, stored_at, postings_json)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    stored_at = excluded.stored_at,
                    postings_json = excluded.postings_json
                """,
                (encoded, current, payload),
            )

    def get_detail(
        self,
        job_id: str,
        max_age_seconds: float,
        *,
        now: float | None = None,
        allow_stale: bool = False,
    ) -> tuple[bool, JobPosting] | None:
        """Return ``(is_fresh, posting)`` for ``job_id`` if cached."""
        current = time.time() if now is None else now
        with self._connect() as conn:
            row = conn.execute(
                "SELECT stored_at, posting_json FROM job_detail_cache WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        if row is None:
            return None
        stored_at, payload = float(row[0]), str(row[1])
        is_fresh = (current - stored_at) < max_age_seconds
        if not is_fresh and not allow_stale:
            return None
        return is_fresh, _deserialize_posting(json.loads(payload))

    def put_detail(
        self,
        job_id: str,
        posting: JobPosting,
        *,
        now: float | None = None,
    ) -> None:
        """Persist a posting detail."""
        current = time.time() if now is None else now
        payload = json.dumps(_serialize_posting(posting), ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO job_detail_cache (job_id, stored_at, posting_json)
                VALUES (?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    stored_at = excluded.stored_at,
                    posting_json = excluded.posting_json
                """,
                (job_id, current, payload),
            )


__all__ = ["JobCacheStore"]
