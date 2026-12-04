"""
backend.domain.job_posting
==========================

Entities and errors for job-posting search. A ``JobPosting`` is the
normalized shape every provider must return, so the rest of the
application never sees a provider-specific payload.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


class JobSearchError(RuntimeError):
    """A provider could not answer. The message must name the cause."""


class JobSearchThrottled(JobSearchError):
    """The provider refused the request for rate limiting.

    Callers are expected to back off and serve a cached or fallback
    result instead of retrying immediately.
    """


@dataclass(frozen=True)
class JobQuery:
    """What the user asked for, already validated.

    ``freshness_seconds`` limits the search to postings published within
    that window (for example ``3600`` for the last hour). ``start`` is the
    zero-based offset used for pagination.
    """

    keywords: str
    location: str | None = None
    freshness_seconds: int | None = None
    start: int = 0

    def __post_init__(self) -> None:
        if not self.keywords or not self.keywords.strip():
            raise ValueError("keywords must not be empty")
        if self.freshness_seconds is not None and self.freshness_seconds <= 0:
            raise ValueError("freshness_seconds must be a positive number of seconds")
        if self.start < 0:
            raise ValueError("start must be zero or greater")


@dataclass(frozen=True)
class JobPosting:
    """One job posting, normalized across providers.

    ``posted_at`` is derived from ``age_text`` when the source only
    exposes a relative age; it stays ``None`` when the source exposes no
    usable date, so that an unknown date is never mistaken for a recent
    one.
    """

    id: str
    title: str
    company: str
    location: str
    url: str
    source: str
    age_text: str | None = None
    posted_at: datetime | None = None
    description: str | None = None
    criteria: dict[str, str] = field(default_factory=dict)
    applicants_text: str | None = None


__all__ = ["JobPosting", "JobQuery", "JobSearchError", "JobSearchThrottled"]
