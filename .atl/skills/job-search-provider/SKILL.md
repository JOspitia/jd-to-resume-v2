---
name: job-search-provider
description: "Trigger: add job provider, new vacancy source, job board provider, provider rate limit, provider registration, job source ranking. Add or change a job-search provider in this repo without breaking the protocol, budgets, cache, or ranking."
license: Apache-2.0
metadata:
  author: "JOspitia"
  version: "1.0"
---

## Activation Contract

Activate when adding a vacancy board, changing a provider, or fixing provider throttling, normalization, registration, budgets, or ranking. Not for CV generation.

## Hard Rules

1. Implement `JobSearchProvider` (`backend/ports/job_search.py:18`): `provider_name`, `search(JobQuery)`, `get_detail(job_id)`.
2. Fill `JobPosting` (`backend/domain/job_posting.py:61-71`); missing data stays `None`, never invented.
3. Empty list means no results; unavailable data raises `JobSearchError`; a quota or 429 raises `JobSearchThrottled` and is never retried inside the provider.
4. Register in `backend/adapters/jobs/factory.py` (constant, `DEFAULT_PROVIDERS`, chain) and export from `backend/adapters/jobs/__init__.py`.
5. Inject `fetch`, `now`, `sleep`, `clock`; keep `timeout=15.0` and `budget_seconds=20.0`.
6. Reuse `parse_relative_age`, `parse_cop_salary`, `normalize_contract`, `resolve_freshness_bucket`; the service owns `detect_modality` and `detect_posting_language`.
7. Match locations on whole words.
8. Tests stay offline: captured fixture plus an injected `fetch`.

## Decision Gates

| Situation | Action |
| --- | --- |
| New board | Copy `assets/provider-skeleton.md` and follow its steps |
| Board needs an API key | Build it only when the key env var is set |
| No server-side filters | Fetch once, filter in memory, and say so in the docstring |
| Detail calls are scarce | Keep `detail_fetch_budget = 0` |
| HTTP 200 whose body names an exhausted quota | Raise `JobSearchThrottled` |
| Board publishes relative age, salary, contract | Use the shared parsers, never a private regex |
| Docs and code disagree | Fix the code and update `docs/research-vacancy-sources.md` |

## Execution Steps

1. Read `references/provider-contract.md` for fields, env vars, budgets, cache keys, ranking, and traps.
2. Create `backend/adapters/jobs/<name>_provider.py` from `assets/provider-skeleton.md`.
3. Implement `search` and `get_detail`, normalizing into `JobPosting`.
4. Register in the factory and `__init__.py`; document the env var in the README.
5. Add `backend/tests/test_<name>_provider.py` plus a fixture in `backend/tests/fixtures/`.
6. Run `python -m pytest -q backend/tests/test_<name>_provider.py backend/tests/test_job_search_factory.py`.

## Output Contract

Return:
- Files created or modified.
- The test command run and its result.
- The env vars the provider needs, and whether it is enabled by default.
- Remaining gaps: missing fixture, board limits, doc drift.

## References

- `references/provider-contract.md` — contract, env vars, budgets, cache keys, ranking inputs, traps.
- `assets/provider-skeleton.md` — provider and test templates, registration steps.
- `docs/research-vacancy-sources.md` — the repository's own source checklist.
