"""
backend.adapters.jobs.factory
=============================

Builds the ordered list of job-search providers from the environment, the
same way :mod:`adapters.llm.factory` builds the LLM cascade.

Configuration
-------------
* ``JOB_SEARCH_ENABLED`` (default ``"1"``) — set to ``"0"`` to turn the
  whole feature off without touching code.
* ``JOB_SEARCH_PROVIDERS`` (default ``"linkedin_guest,computrabajo,
  magneto,getonboard,buscotrabajo"``) — comma separated provider names,
  tried in order. Unknown names are ignored so a typo cannot take the
  endpoint down.
* ``SERPAPI_API_KEY`` — the API key of SerpApi. The SerpApi provider is
  only built when the key is set, and it is never part of the default
  chain: its free tier is 250 searches per month, so it is opt-in
  through ``JOB_SEARCH_PROVIDERS``.

The default chain is LinkedIn first, because it is the source the user
asked for, and the Colombian boards as the rest of the chain:
LinkedIn throttles hard per IP, and a throttled provider is skipped
without losing the search (see the time budget of the adapters). The
chain is ordered from the cheapest and most local to the broadest:
Computrabajo, then Magneto365, Get on Board, whose feed covers Latin
America, and finally BuscoTrabajo, the keyless aggregator that
publishes the postings of several boards at once. A deployment that
wants another chain sets ``JOB_SEARCH_PROVIDERS``.

Every provider of the chain is asked
------------------------------------
The chain is not a fallback list anymore: the service asks **every**
provider of it and merges what they answered. The order still decides
two things: which source represents a posting that two of them publish
(the first occurrence wins) and how the pages of the sources are
interleaved in the list. A deployment that wants another chain sets
``JOB_SEARCH_PROVIDERS``.
"""

from __future__ import annotations

import os

from adapters.jobs.buscotrabajo_provider import BuscoTrabajoJobProvider
from adapters.jobs.computrabajo_provider import ComputrabajoJobProvider
from adapters.jobs.getonboard_provider import GetOnBoardJobProvider
from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider
from adapters.jobs.magneto_provider import MagnetoJobProvider
from adapters.jobs.serpapi_provider import API_KEY_ENV, SerpApiJobProvider
from ports.job_search import JobSearchProvider

BUSCOTRABAJO = "buscotrabajo"
COMPUTRABAJO = "computrabajo"
GETONBOARD = "getonboard"
LINKEDIN_GUEST = "linkedin_guest"
MAGNETO = "magneto"
SERPAPI = "serpapi"

#: The chain used when ``JOB_SEARCH_PROVIDERS`` is not set.
DEFAULT_PROVIDERS: tuple[str, ...] = (
    LINKEDIN_GUEST,
    COMPUTRABAJO,
    MAGNETO,
    GETONBOARD,
    BUSCOTRABAJO,
)


def build_job_search_providers() -> list[JobSearchProvider]:
    """Return the configured providers, in the order of the chain."""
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
        elif name == BUSCOTRABAJO:
            providers.append(BuscoTrabajoJobProvider())
        elif name == SERPAPI:
            # The provider needs an API key: without one it is not built
            # at all, so a deployment without the key behaves exactly as
            # it did before.
            if os.getenv(API_KEY_ENV, "").strip():
                providers.append(SerpApiJobProvider())
    return providers


__all__ = [
    "BUSCOTRABAJO",
    "COMPUTRABAJO",
    "DEFAULT_PROVIDERS",
    "GETONBOARD",
    "LINKEDIN_GUEST",
    "MAGNETO",
    "SERPAPI",
    "build_job_search_providers",
]
