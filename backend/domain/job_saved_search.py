"""
backend.domain.job_saved_search
=================================

Entities and errors of the saved searches and of the new-posting
alerts.

A saved search is the user's own query, kept between sessions: the
role, the location, the freshness window, the language and the
modality, plus the reference to the CV it was saved with (if any).

The frequency floor lives here too
----------------------------------
The provider limits per IP and the polling is what drains that budget
fastest, so a poll that arrives too soon is *refused* (not queued and
not silently delayed): the error says when the search may run again.
The floor is not a soft preference — the provider answers 429 after a
handful of requests, and a chatty poll would take the whole feature
down with it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

#: Language filter that keeps every posting.
LANGUAGE_ANY = "any"
#: Modality filter that keeps every posting.
MODALITY_ANY = "any"


class SavedSearchError(RuntimeError):
    """Something went wrong with a saved search."""


class SavedSearchNotFound(SavedSearchError):
    """The saved search does not exist (it was never created or deleted)."""


class PollFloorNotElapsed(SavedSearchError):
    """The poll was asked for too soon after the previous one.

    ``next_poll_at`` is the moment the search may be polled again; the
    caller shows it to the user instead of pretending the poll ran.
    """

    def __init__(self, message: str, *, next_poll_at: datetime) -> None:
        super().__init__(message)
        self.next_poll_at = next_poll_at


class JobAlertsDisabled(SavedSearchError):
    """The polling is switched off on this server (``JOB_ALERTS_ENABLED=0``)."""


@dataclass(frozen=True)
class SavedSearch:
    """One search the user saved, with the filters it carries."""

    id: str
    name: str
    keywords: str
    location: str | None = None
    freshness_seconds: int | None = None
    language: str = LANGUAGE_ANY
    modality: str = MODALITY_ANY
    cv_id: str | None = None
    created_at: datetime | None = None
    last_polled_at: datetime | None = None
    alerts_enabled: bool = True


@dataclass(frozen=True)
class SeenPosting:
    """A posting the saved search already saw.

    ``first_seen_at`` is when the posting showed up for the first time:
    it never changes, so a posting the provider keeps listing stays
    "old" and is not reported as new again.
    """

    saved_search_id: str
    posting_id: str
    first_seen_at: datetime
    title: str = ""
    company: str = ""
    location: str = ""
    age_text: str | None = None
    url: str = ""


@dataclass(frozen=True)
class NewPosting:
    """A posting the alert found, in the reduced shape the alert exposes."""

    id: str
    title: str
    company: str
    location: str
    age_text: str | None = None
    url: str = ""


@dataclass(frozen=True)
class PollResult:
    """What one poll of one saved search found.

    ``polled`` is ``False`` when the floor stopped the poll: nothing was
    asked to the provider and ``new_postings`` is empty.
    ``next_poll_at`` is when the search may run again.
    """

    saved_search_id: str
    new_postings: tuple[NewPosting, ...] = ()
    count: int = 0
    polled: bool = True
    next_poll_at: datetime | None = None


__all__ = [
    "JobAlertsDisabled",
    "LANGUAGE_ANY",
    "MODALITY_ANY",
    "NewPosting",
    "PollFloorNotElapsed",
    "PollResult",
    "SavedSearch",
    "SavedSearchError",
    "SavedSearchNotFound",
    "SeenPosting",
]
