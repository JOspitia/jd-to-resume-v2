"""
backend.application.services.job_alert_service
===============================================

Polls the saved searches and reports the postings they had not seen
yet.

The floor
---------
A saved search is polled only when ``now - last_polled_at`` is at least
``poll_interval_seconds`` (one hour by default). A search polled a
moment ago is *skipped*: the provider is never asked again before the
floor, and the caller is told when the search may run next.

The floor is enforced here and not in the router, because it is a
property of the polling, not of the HTTP call: every caller (the
endpoint of one search, the sweep of all of them) goes through the
same check, and the moment of the last poll lives in the store, so the
floor survives a restart of the backend.

A provider that refuses still consumes the floor: the point of the
floor is to protect the provider, not to reward a failure.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable, Protocol

from domain.job_saved_search import (
    JobAlertsDisabled,
    NewPosting,
    PollFloorNotElapsed,
    PollResult,
    SavedSearch,
    SavedSearchNotFound,
)

#: Default floor of the polling: one hour.
DEFAULT_POLL_INTERVAL_SECONDS = 3600


class _SearchService(Protocol):
    def search(self, keywords: str, **kwargs) -> object: ...


class _Store(Protocol):
    def get(self, saved_search_id: str) -> SavedSearch | None: ...

    def list(self) -> list[SavedSearch]: ...

    def list_seen(self, saved_search_id: str) -> list[object]: ...

    def mark_seen(self, saved_search_id: str, posting_id: str, **kwargs) -> bool: ...

    def touch_polled(self, saved_search_id: str, when: datetime) -> None: ...


class JobAlertService:
    """Runs the polls of the saved searches and keeps what they found."""

    def __init__(
        self,
        *,
        store: _Store,
        search_service: _SearchService,
        poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
        now: Callable[[], datetime] = datetime.now,
        enabled: bool = True,
    ) -> None:
        self._store = store
        self._search_service = search_service
        self._poll_interval_seconds = poll_interval_seconds
        self._now = now
        self._enabled = enabled

    # -- public API ---------------------------------------------------------

    @property
    def poll_interval_seconds(self) -> int:
        """The floor of the polling, in seconds."""
        return self._poll_interval_seconds

    @property
    def store(self) -> _Store:
        """The store the service persists in."""
        return self._store

    @property
    def enabled(self) -> bool:
        """False when the polling is switched off on this server."""
        return self._enabled

    def poll(self, saved_search_id: str) -> PollResult:
        """Poll one saved search and return the postings that are new.

        Raises :class:`PollFloorNotElapsed` when the search was polled
        too recently, :class:`SavedSearchNotFound` when it does not
        exist and :class:`JobAlertsDisabled` when the polling is off.
        """
        if not self._enabled:
            raise JobAlertsDisabled(
                "The new-vacancy alerts are switched off on this server "
                "(JOB_ALERTS_ENABLED=0)."
            )

        saved = self._store.get(saved_search_id)
        if saved is None:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")

        now = self._now()
        interval = timedelta(seconds=self._poll_interval_seconds)

        if saved.last_polled_at is not None:
            elapsed = (now - saved.last_polled_at).total_seconds()
            if elapsed < self._poll_interval_seconds:
                next_poll_at = saved.last_polled_at + interval
                raise PollFloorNotElapsed(
                    f"This saved search was polled at {saved.last_polled_at.isoformat()}; "
                    f"it can be polled again at {next_poll_at.isoformat()} "
                    f"(the polling floor is {self._poll_interval_seconds} seconds).",
                    next_poll_at=next_poll_at,
                )

        # The floor is consumed before the provider is asked: a provider
        # that refuses must not be asked again right away.
        self._store.touch_polled(saved_search_id, now)

        result = self._search_service.search(
            saved.keywords,
            location=saved.location,
            freshness_seconds=saved.freshness_seconds,
            language=saved.language,
            modality=saved.modality,
        )

        new_postings: list[NewPosting] = []
        for posting in getattr(result, "postings", ()):
            is_new = self._store.mark_seen(
                saved_search_id,
                posting.id,
                first_seen_at=now,
                title=posting.title,
                company=posting.company,
                location=posting.location,
                age_text=posting.age_text,
                url=posting.url,
            )
            if is_new:
                new_postings.append(
                    NewPosting(
                        id=posting.id,
                        title=posting.title,
                        company=posting.company,
                        location=posting.location,
                        age_text=posting.age_text,
                        url=posting.url,
                    )
                )

        return PollResult(
            saved_search_id=saved_search_id,
            new_postings=tuple(new_postings),
            count=len(new_postings),
            polled=True,
            next_poll_at=now + interval,
        )

    def poll_all(self) -> list[PollResult]:
        """Poll every saved search that has the alerts on.

        The searches that the floor stops are reported with
        ``polled=False`` and the moment they may run again: they were
        skipped, not failed.
        """
        if not self._enabled:
            return []

        results: list[PollResult] = []
        for saved in self._store.list():
            if not saved.alerts_enabled:
                continue
            try:
                results.append(self.poll(saved.id))
            except PollFloorNotElapsed as exc:
                results.append(
                    PollResult(
                        saved_search_id=saved.id,
                        new_postings=(),
                        count=0,
                        polled=False,
                        next_poll_at=exc.next_poll_at,
                    )
                )
        return results

    def list_new(self, saved_search_id: str) -> list[NewPosting]:
        """The postings the last poll of the saved search found.

        It never polls: the provider is not asked, the answer comes from
        what the last poll recorded.
        """
        saved = self._store.get(saved_search_id)
        if saved is None:
            raise SavedSearchNotFound(f"Saved search {saved_search_id!r} was not found.")
        if saved.last_polled_at is None:
            return []

        return [
            NewPosting(
                id=posting.posting_id,
                title=posting.title,
                company=posting.company,
                location=posting.location,
                age_text=posting.age_text,
                url=posting.url,
            )
            for posting in self._store.list_seen(saved_search_id)
            if posting.first_seen_at is not None
            and posting.first_seen_at >= saved.last_polled_at
        ]

    def new_count(self, saved_search_id: str) -> int:
        """How many postings the last poll of the saved search found."""
        return len(self.list_new(saved_search_id))


__all__ = ["DEFAULT_POLL_INTERVAL_SECONDS", "JobAlertService"]
