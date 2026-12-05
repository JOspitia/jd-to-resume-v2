"""Adapters that implement :mod:`ports.job_search`."""

from __future__ import annotations

__all__ = [
    "BuscoTrabajoJobProvider",
    "LinkedInGuestJobProvider",
    "SerpApiJobProvider",
]

from adapters.jobs.buscotrabajo_provider import BuscoTrabajoJobProvider
from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider
from adapters.jobs.serpapi_provider import SerpApiJobProvider
