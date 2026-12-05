"""
Tests for the job-search provider factory and the composition root.

The wiring test boots ``main`` and asserts the endpoints are registered,
so a provider factory that is never included cannot pass unnoticed.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from adapters.jobs.buscotrabajo_provider import BuscoTrabajoJobProvider
from adapters.jobs.computrabajo_provider import ComputrabajoJobProvider
from adapters.jobs.factory import build_job_search_providers
from adapters.jobs.getonboard_provider import GetOnBoardJobProvider
from adapters.jobs.linkedin_guest_provider import LinkedInGuestJobProvider
from adapters.jobs.magneto_provider import MagnetoJobProvider
from adapters.jobs.serpapi_provider import SerpApiJobProvider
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
        "buscotrabajo",
    ]
    assert isinstance(providers[0], LinkedInGuestJobProvider)


def test_the_default_chain_holds_every_colombian_board(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.delenv("JOB_SEARCH_PROVIDERS", raising=False)

    providers = build_job_search_providers()

    assert isinstance(providers[2], MagnetoJobProvider)
    assert isinstance(providers[3], GetOnBoardJobProvider)
    assert isinstance(providers[4], BuscoTrabajoJobProvider)


def test_the_serpapi_provider_is_not_built_without_a_key(monkeypatch) -> None:
    """SerpApi answers 401 without a key, and its free tier is 250
    searches per month: without the key the provider is not built at
    all, and the app behaves exactly as it did before."""
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.delenv("JOB_SEARCH_PROVIDERS", raising=False)
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    providers = build_job_search_providers()

    assert "serpapi" not in [provider.provider_name for provider in providers]


def test_the_serpapi_provider_is_not_built_when_it_is_asked_for_without_a_key(
    monkeypatch,
) -> None:
    """Asking for a provider that cannot work must not take the endpoint
    down: the name is ignored, as an unknown name is."""
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.setenv("JOB_SEARCH_PROVIDERS", "serpapi,linkedin_guest")
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    providers = build_job_search_providers()

    assert [provider.provider_name for provider in providers] == ["linkedin_guest"]


def test_the_serpapi_provider_is_built_when_the_key_is_set(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.setenv("JOB_SEARCH_PROVIDERS", "serpapi")
    monkeypatch.setenv("SERPAPI_API_KEY", "a-key")

    providers = build_job_search_providers()

    assert [provider.provider_name for provider in providers] == ["serpapi"]
    assert isinstance(providers[0], SerpApiJobProvider)


def test_the_serpapi_provider_is_not_part_of_the_default_chain(monkeypatch) -> None:
    """It spends the quota of the month: it is opt-in."""
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.delenv("JOB_SEARCH_PROVIDERS", raising=False)
    monkeypatch.setenv("SERPAPI_API_KEY", "a-key")

    providers = build_job_search_providers()

    assert "serpapi" not in [provider.provider_name for provider in providers]


def test_the_buscotrabajo_provider_can_be_chosen_on_its_own(monkeypatch) -> None:
    monkeypatch.delenv("JOB_SEARCH_ENABLED", raising=False)
    monkeypatch.setenv("JOB_SEARCH_PROVIDERS", "buscotrabajo")

    providers = build_job_search_providers()

    assert [provider.provider_name for provider in providers] == ["buscotrabajo"]
    assert isinstance(providers[0], BuscoTrabajoJobProvider)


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


def test_the_serpapi_provider_declares_its_own_cache_and_budget() -> None:
    """SerpApi spends one credit of the quota of the month per search:
    its page stays cached half an hour and it is asked at most twenty
    times per hour."""
    assert SerpApiJobProvider.cache_ttl_seconds == 1800
    assert SerpApiJobProvider.max_searches_per_hour == 20


def test_the_buscotrabajo_provider_declares_its_own_cache_and_budget() -> None:
    """The free sample of BuscoTrabajo answers 429 after a handful of
    requests: its page stays cached half an hour and it is asked at most
    ten times per hour."""
    assert BuscoTrabajoJobProvider.cache_ttl_seconds == 1800
    assert BuscoTrabajoJobProvider.max_searches_per_hour == 10


def test_the_other_providers_have_no_budget_and_the_global_ttl() -> None:
    """The boards with no quota are asked as often as the user asks, and
    their page expires with the TTL of the service."""
    for provider in (
        LinkedInGuestJobProvider,
        ComputrabajoJobProvider,
        MagnetoJobProvider,
        GetOnBoardJobProvider,
    ):
        assert provider.cache_ttl_seconds is None
        assert provider.max_searches_per_hour is None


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
