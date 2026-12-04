"""
backend.adapters.jobs.factory
=============================

Builds the ordered list of job-search providers from the environment, the
same way :mod:`adapters.llm.factory` builds the LLM cascade.

Configuration
-------------
* ``JOB_SEARCH_ENABLED`` (default ``"1"``) — set to ``"0"`` to turn the
  whole feature off without touching code.
* ``JOB_SEARCH_PROVIDERS`` (default ``"linkedin_guest"``) — comma
  separated provider names, tried in order. Unknown names are ignored so
  a typo cannot take the endpoint down.
"""

from __future__ import annotations

import os

from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider
from ports.job_search import JobSearchProvider

LINKEDIN_GUEST = "linkedin_guest"


def build_job_search_providers() -> list[JobSearchProvider]:
    """Return the configured providers, in priority order."""
    if os.getenv("JOB_SEARCH_ENABLED", "1") == "0":
        return []

    raw = os.getenv("JOB_SEARCH_PROVIDERS", LINKEDIN_GUEST)
    providers: list[JobSearchProvider] = []
    for name in (part.strip() for part in raw.split(",")):
        if name == LINKEDIN_GUEST:
            providers.append(LinkedInGuestJobProvider())
    return providers


__all__ = ["LINKEDIN_GUEST", "build_job_search_providers"]
