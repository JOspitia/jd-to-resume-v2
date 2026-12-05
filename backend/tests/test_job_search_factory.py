"""
Tests for the job-search provider factory and the composition root.

The wiring test boots ``main`` and asserts the endpoints are registered,
so a provider factory that is never included cannot pass unnoticed.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from adapters.jobs.factory import build_job_search_providers
from adapters.jobs.getonboard_provider import GetOnBoardJobProvider
from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider
from adapters.jobs.magneto_provider import MagnetoJobProvider
from application.services.cv_text_store import CvTextStore
from application.services.job_match_service import JobMatchService


def test_default_configuration_uses_the_linkedin_guest_provider(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.delenv("JOB_SEARCH_PROVIDERS", raising=False)

    providers = build_job_search_providers()

    # The default chain is LinkedIn first, with the Colombian boards as
    # the automatic fallbacks: LinkedIn is the source the user asked
    # for, and the fallbacks are what keeps a search alive when it
    # throttles.
    assert [p.provider_name for p in providers] == [
        "linkedin_guest",
        "computrabajo",
        "magneto",
        "getonboard",
    ]
    assert isinstance(providers[0], LinkedInGuestJobProvider)


def test_the_default_chain_holds_every_colombian_board(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.delenv("JOB_SEARCH_PROVIDERS", raising=False)

    providers = build_job_search_providers()

    assert isinstance(providers[2], MagnetoJobProvider)
    assert isinstance(providers[3], GetOnBoardJobProvider)


def test_the_new_boards_can_be_chosen_on_their_own(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.setenv("JOB_SEARCH_PROVIDERS", "magneto,getonboard")

    providers = build_job_search_providers()

    assert [provider.provider_name for provider in providers] == [
        "magneto",
        "getonboard",
    ]
    assert isinstance(providers[0], MagnetoJobProvider)
    assert isinstance(providers[1], GetOnBoardJobProvider)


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
    assert "/api/jobs/cv" in paths
    assert "/api/jobs/match" in paths


def test_the_match_dependencies_are_wired_in_the_composition_root() -> None:
    import main

    assert isinstance(main._cv_text_store, CvTextStore)
    assert isinstance(main._job_match_service, JobMatchService)
    # The match service must reuse the shared LLM orchestrator and the
    # same search service the router uses, so there is one source of truth.
    assert main._job_match_service._llm is main._llm_orchestrator
    assert main._job_match_service._search_service is main._job_search_service
    assert main._job_match_service._cv_store is main._cv_text_store
