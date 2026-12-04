"""
Tests for the job-search provider factory and the composition root.

The wiring test boots ``main`` and asserts the endpoints are registered,
so a provider factory that is never included cannot pass unnoticed.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from adapters.jobs.factory import build_job_search_providers
from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider


def test_default_configuration_uses_the_linkedin_guest_provider(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.delenv("JOB_SEARCH_PROVIDERS", raising=False)

    providers = build_job_search_providers()

    assert len(providers) == 1
    assert isinstance(providers[0], LinkedInGuestJobProvider)
    assert providers[0].provider_name == "linkedin_guest"


def test_feature_can_be_turned_off(monkeypatch) -> None:
    monkeypatch.setenv("JOB_SEARCH_ENABLED", "0")

    assert build_job_search_providers() == []


def test_empty_provider_list_yields_no_providers(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.setenv("JOB_SEARCH_PROVIDERS", "  ")

    assert build_job_search_providers() == []


def test_unknown_provider_names_are_ignored(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.setenv("JOB_SEARCH_PROVIDERS", "typo,linkedin_guest")

    providers = build_job_search_providers()

    assert [p.provider_name for p in providers] == ["linkedin_guest"]


def test_jobs_endpoints_are_registered_in_the_app() -> None:
    import main

    paths = set(main.app.openapi()["paths"])

    assert "/api/jobs/search" in paths
    assert "/api/jobs/{job_id}" in paths
