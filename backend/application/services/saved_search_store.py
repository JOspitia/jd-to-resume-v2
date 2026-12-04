"""
backend.application.services.saved_search_store
=================================================

SQLite persistence of the saved searches and of the postings they
already saw.

Why SQLite and not a file of JSON
---------------------------------
The saved searches and the moment of the last poll have to survive a
restart of the backend: the polling floor is computed from
``last_polled_at``, and a floor that forgets on restart would hammer
the provider exactly when it limits per IP. ``sqlite3`` comes with the
standard library, so this costs no dependency.

Why the postings carry their own data
-------------------------------------
The alert has to show *what* is new (title, company, location, age
and link) without asking the provider again — a detail fetch is a
provider request, and the provider is the scarce resource here. So the
row of a seen posting keeps the fields the alert shows; the first
moment it was seen is never overwritten, which is what makes "new"
meaningful.

The clock is injected, so the tests never wait for anything.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import uuid
from datetime import datetime
from typing import Callable

from domain.job_saved_search import (
    LANGUAGE_ANY,
    MODALITY_ANY,
    SavedSearch,
    SavedSearchNotFound,
    SeenPosting,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS saved_searches (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    keywords TEXT NOT NULL,
    location TEXT,
    freshness_seconds INTEGER,
    language TEXT NOT NULL DEFAULT 'any',
    modality TEXT NOT NULL DEFAULT 'any',
    cv_id TEXT,
    created_at TEXT NOT NULL,
    last_polled_at TEXT,
    alerts_enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS seen_postings (
    saved_search_id TEXT NOT NULL,
    posting_id TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    company TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    age_text TEXT,
    url TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (saved_search_id, posting_id)
);

CREATE INDEX IF NOT EXISTS idx_seen_postings_search
    ON seen_postings (saved_search_id);
"""


def _to_iso(value: datetime) -> str:
    """Serialize a moment; the format sorts lexicographically."""
    return value.isoformat()


def _from_iso(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value)


class SavedSearchStore:
    """Saved searches and the postings they already saw, on SQLite."""

    def __init__(
        self,
        path: str,
        *,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._path = path
        self._now = now
        self._lock = threading.RLock()

        directory = os.path.dirname(os.path.abspath(path))
        if directory:
            os.makedirs(directory, exist_ok=True)

        # ``check_same_thread=False``: the search runs in a worker thread
        # and the store is shared with the request handlers. The lock
        # below keeps the writes serialized.
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # -- public API ---------------------------------------------------------

    def create(
        self,
        *,
        name: str,
        keywords: str,
        location: str | None = None,
        freshness_seconds: int | None = None,
        language: str = LANGUAGE_ANY,
        modality: str = MODALITY_ANY,
        cv_id: str | None = None,
        alerts_enabled: bool = True,
    ) -> SavedSearch:
        """Save a new search and return it."""
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("The name of the saved search must not be blank.")
        clean_keywords = (keywords or "").strip()
        if not clean_keywords:
            raise ValueError("The keywords of the saved search must not be blank.")

        created_at = self._now()
        saved = SavedSearch(
            id=uuid.uuid4().hex,
            name=clean_name,
            keywords=clean_keywords,
            location=location,
            freshness_seconds=freshness_seconds,
            language=language,
            modality=modality,
            cv_id=cv_id,
            created_at=created_at,
            last_polled_at=None,
            alerts_enabled=alerts_enabled,
        )

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO saved_searches (
                    id, name, keywords, location, freshness_seconds, language,
                    modality, cv_id, created_at, last_polled_at, alerts_enabled
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    saved.id,
                    saved.name,
                    saved.keywords,
                    saved.location,
                    saved.freshness_seconds,
                    saved.language,
                    saved.modality,
                    saved.cv_id,
                    _to_iso(created_at),
                    None,
                    1 if saved.alerts_enabled else 0,
                ),
            )
            self._conn.commit()
        return saved

    def list(self) -> list[SavedSearch]:
        """Every saved search, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM saved_searches ORDER BY created_at ASC, rowid ASC"
            ).fetchall()
        return [_to_saved_search(row) for row in rows]

    def get(self, saved_search_id: str) -> SavedSearch | None:
        """One saved search, or ``None`` when it does not exist."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM saved_searches WHERE id = ?", (saved_search_id,)
            ).fetchone()
        return _to_saved_search(row) if row is not None else None

    def delete(self, saved_search_id: str) -> bool:
        """Delete a saved search and the postings it had seen."""
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM saved_searches WHERE id = ?", (saved_search_id,)
            )
            deleted = cursor.rowcount > 0
            self._conn.execute(
                "DELETE FROM seen_postings WHERE saved_search_id = ?", (saved_search_id,)
            )
            self._conn.commit()
        return deleted

    def rename(self, saved_search_id: str, name: str) -> SavedSearch:
        """Give the saved search another name."""
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("The name of the saved search must not be blank.")
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE saved_searches SET name = ? WHERE id = ?",
                (clean_name, saved_search_id),
            )
            self._conn.commit()
        if cursor.rowcount == 0:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")
        saved = self.get(saved_search_id)
        if saved is None:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")
        return saved

    def set_cv(self, saved_search_id: str, cv_id: str | None) -> SavedSearch:
        """Point the saved search at a CV (or forget it)."""
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE saved_searches SET cv_id = ? WHERE id = ?",
                (cv_id, saved_search_id),
            )
            self._conn.commit()
        if cursor.rowcount == 0:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")
        saved = self.get(saved_search_id)
        if saved is None:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")
        return saved

    def set_alerts_enabled(self, saved_search_id: str, enabled: bool) -> SavedSearch:
        """Turn the alerts of the saved search on or off."""
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE saved_searches SET alerts_enabled = ? WHERE id = ?",
                (1 if enabled else 0, saved_search_id),
            )
            self._conn.commit()
        if cursor.rowcount == 0:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")
        saved = self.get(saved_search_id)
        if saved is None:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")
        return saved

    def touch_polled(self, saved_search_id: str, when: datetime) -> None:
        """Record the moment the saved search was polled.

        It is written *before* the provider is asked, so a provider that
        refuses still consumes the floor: the point of the floor is to
        protect the provider, not to reward a failure.
        """
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE saved_searches SET last_polled_at = ? WHERE id = ?",
                (_to_iso(when), saved_search_id),
            )
            self._conn.commit()
        if cursor.rowcount == 0:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")

    def mark_seen(
        self,
        saved_search_id: str,
        posting_id: str,
        *,
        first_seen_at: datetime | None = None,
        title: str = "",
        company: str = "",
        location: str = "",
        age_text: str | None = None,
        url: str = "",
    ) -> bool:
        """Record a posting of the saved search.

        Returns ``True`` when the posting had not been seen before (so
        it is new) and ``False`` when it was already known. The moment
        of the first sighting is never overwritten.
        """
        seen_at = first_seen_at if first_seen_at is not None else self._now()
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO seen_postings (
                    saved_search_id, posting_id, first_seen_at,
                    title, company, location, age_text, url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    saved_search_id,
                    posting_id,
                    _to_iso(seen_at),
                    title,
                    company,
                    location,
                    age_text,
                    url,
                ),
            )
            self._conn.commit()
        return cursor.rowcount > 0

    def list_seen(self, saved_search_id: str) -> list[SeenPosting]:
        """The postings the saved search already saw, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM seen_postings
                WHERE saved_search_id = ?
                ORDER BY first_seen_at ASC, rowid ASC
                """,
                (saved_search_id,),
            ).fetchall()
        return [
            SeenPosting(
                saved_search_id=row["saved_search_id"],
                posting_id=row["posting_id"],
                first_seen_at=_from_iso(row["first_seen_at"]),
                title=row["title"] or "",
                company=row["company"] or "",
                location=row["location"] or "",
                age_text=row["age_text"],
                url=row["url"] or "",
            )
            for row in rows
        ]

    def close(self) -> None:
        """Close the database. Calling it twice is harmless."""
        with self._lock:
            self._conn.close()


def _to_saved_search(row: sqlite3.Row) -> SavedSearch:
    return SavedSearch(
        id=row["id"],
        name=row["name"],
        keywords=row["keywords"],
        location=row["location"],
        freshness_seconds=row["freshness_seconds"],
        language=row["language"] or LANGUAGE_ANY,
        modality=row["modality"] or MODALITY_ANY,
        cv_id=row["cv_id"],
        created_at=_from_iso(row["created_at"]),
        last_polled_at=_from_iso(row["last_polled_at"]),
        alerts_enabled=bool(row["alerts_enabled"]),
    )


__all__ = ["SavedSearchStore"]
