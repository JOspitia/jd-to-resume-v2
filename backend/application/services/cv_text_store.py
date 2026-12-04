"""
backend.application.services.cv_text_store
=========================================

In-memory store for the text of the CV the user uploaded for matching.

Why in memory and not on disk
-----------------------------
The CV text is only needed between "upload my CV" and "match this
vacancy", in the same session. Keeping it out of the filesystem avoids
storing a copy of a personal document that nothing else reads. The cost
is that a server restart loses it and the frontend must upload again;
entries also expire and the store is bounded.
"""

from __future__ import annotations

import time
import uuid
from typing import Callable

_DEFAULT_TTL_SECONDS = 1800.0
_DEFAULT_MAX_ENTRIES = 50


class CvTextStore:
    """Maps a short-lived ``cv_id`` to the extracted CV text."""

    def __init__(
        self,
        *,
        ttl_seconds: float = _DEFAULT_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = _DEFAULT_MAX_ENTRIES,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._max_entries = max_entries
        # cv_id -> (stored_at, text)
        self._entries: dict[str, tuple[float, str]] = {}

    def put(self, text: str) -> str:
        """Store ``text`` and return its ``cv_id``."""
        if not text or not text.strip():
            raise ValueError("CV text must not be empty")
        self._drop_expired()
        if len(self._entries) >= self._max_entries:
            oldest = min(self._entries, key=lambda key: self._entries[key][0])
            del self._entries[oldest]
        cv_id = uuid.uuid4().hex
        self._entries[cv_id] = (self._clock(), text)
        return cv_id

    def get(self, cv_id: str) -> str | None:
        """Return the CV text, or ``None`` when unknown or expired."""
        entry = self._entries.get(cv_id)
        if entry is None:
            return None
        stored_at, text = entry
        if (self._clock() - stored_at) >= self._ttl_seconds:
            del self._entries[cv_id]
            return None
        return text

    def __len__(self) -> int:
        self._drop_expired()
        return len(self._entries)

    def _drop_expired(self) -> None:
        now = self._clock()
        expired = [
            key for key, (stored_at, _) in self._entries.items() if (now - stored_at) >= self._ttl_seconds
        ]
        for key in expired:
            del self._entries[key]


__all__ = ["CvTextStore"]
