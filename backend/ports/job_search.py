"""
backend.ports.job_search
========================

Port for any source of job postings (LinkedIn guest endpoints, job-board
APIs, aggregators). Adapters normalize their own payloads into
:class:`~domain.job_posting.JobPosting` before returning.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.job_posting import JobPosting, JobQuery


@runtime_checkable
class JobSearchProvider(Protocol):
    """Searches job postings and resolves the full detail of one posting."""

    provider_name: str
    """Identifier of the source, copied into every ``JobPosting.source``."""

    def search(self, query: JobQuery) -> list[JobPosting]:
        """Return the postings matching ``query``, newest first when the
        source allows it. An empty list means "no results", never "no
        data available" — the latter must raise ``JobSearchError``."""
        ...

    def get_detail(self, job_id: str) -> JobPosting | None:
        """Return the full posting (description, criteria) or ``None``
        when the source no longer has it."""
        ...


__all__ = ["JobSearchProvider"]
