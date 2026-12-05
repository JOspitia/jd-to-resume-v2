"""
backend.adapters.jobs.factory
=============================

Builds the ordered list of job-search providers from the environment, the
same way :mod:`adapters.llm.factory` builds the LLM cascade.

Configuration
-------------
* ``JOB_SEARCH_ENABLED`` (default ``"1"``) — set to ``"0"`` to turn the
  whole feature off without touching code.
* ``JOB_SEARCH_PROVIDERS`` (default ``"linkedin_guest,computrabajo,magneto,getonboard"``) —
  comma separated provider names, tried in order. Unknown names are
  ignored so a typo cannot take the endpoint down.

The default chain is LinkedIn first, because it is the source the user
asked for, and the Colombian boards as the automatic fallbacks:
LinkedIn throttles hard per IP, and a throttled provider hands over to
the next one at once (see the time budget of the adapters). The
fallbacks are ordered from the cheapest and most local to the broadest:
Computrabajo, then Magneto365 and finally Get on Board, whose feed
covers Latin America. A deployment that wants another chain sets
``JOB_SEARCH_PROVIDERS``.
"""

from __future__ import annotations

import os

from adapters.jobs.computrabajo_provider import ComputrabajoJobProvider
from adapters.jobs.getonboard_provider import GetOnBoardJobProvider
from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider
from adapters.jobs.magneto_provider import MagnetoJobProvider
from ports.job_search import JobSearchProvider

COMPUTRABAJO = "computrabajo"
GETONBOARD = "getonboard"
LINKEDIN_GUEST = "linkedin_guest"
MAGNETO = "magneto"

#: The chain used when ``JOB_SEARCH_PROVIDERS`` is not set.
DEFAULT_PROVIDERS: tuple[str, ...] = (
    LINKEDIN_GUEST,
    COMPUTRABAJO,
    MAGNETO,
    GETONBOARD,
)


def build_job_search_providers() -> list[JobSearchProvider]:
    """Return the configured providers, in priority order."""
    if os.getenv("JOB_SEARCH_ENABLED", "1") == "0":
        return []

    raw = os.getenv("JOB_SEARCH_PROVIDERS")
    names = raw.split(",") if raw is not None else list(DEFAULT_PROVIDERS)
    providers: list[JobSearchProvider] = []
    for name in (part.strip() for part in names):
        if name == LINKEDIN_GUEST:
            providers.append(LinkedInGuestJobProvider())
        elif name == COMPUTRABAJO:
            providers.append(ComputrabajoJobProvider())
        elif name == MAGNETO:
            providers.append(MagnetoJobProvider())
        elif name == GETONBOARD:
            providers.append(GetOnBoardJobProvider())
    return providers


__all__ = [
    "COMPUTRABAJO",
    "DEFAULT_PROVIDERS",
    "GETONBOARD",
    "LINKEDIN_GUEST",
    "MAGNETO",
    "build_job_search_providers",
]
