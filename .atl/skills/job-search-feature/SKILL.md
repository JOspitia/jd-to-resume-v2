---
name: job-search-feature
description: "Trigger: add a vacancy endpoint, job search returns empty, saved searches, job alerts, rank postings by match, jobs tab, provider 429, pre-score. Change the vacancy-search feature layer without breaking its cost, ranking, or state rules."
license: Apache-2.0
metadata:
  author: "JOspitia"
  version: "1.0"
---

## Activation Contract

Activate when changing the vacancy-search feature: endpoints and scopes, the service, caching, pre-scoring, matching, saved searches, alerts, or the jobs UI. Not for fetching one board — that is `job-search-provider`.

## Hard Rules

1. Forward only what the request asked for. — `backend/routes/jobs_router.py:271`
2. `sort=match` without a CV is 422, never a silent recent list. — `backend/routes/jobs_router.py:262`
3. A throttled or failed provider is 503 with the real cause, never an empty list. — `backend/routes/jobs_router.py:18-20`
4. Every jobs endpoint has its own rate-limit scope. — `backend/routes/jobs_router.py:247,425,436,473`
5. Compute the pre-score after the cache lookup; ranking never costs a provider request. — `backend/application/services/job_search_service.py:623`
6. The pre-score stays deterministic and LLM-free; an unscoreable component redistributes its weight. — `backend/domain/job_prescore.py:42`
7. The deep match is exactly one LLM call, on demand. — `backend/application/services/job_match_service.py:57`
8. The CV text stays in memory with a TTL and an entry cap. — `backend/application/services/cv_text_store.py:22`
9. The poll floor lives in the alert service, survives a restart; `poll_all()` is never exposed. — `backend/application/services/job_alert_service.py:40`
10. Declare `/jobs/saved-searches` before `/jobs/{job_id}`. — `backend/routes/jobs_router.py:262-264`
11. Stop and ask before adding a dependency or a paid key; do not change `DEFAULT_PROVIDERS`. — `odd/tasks/job-search-improvements.md:80`

## Decision Gates

| Situation | Action |
| --- | --- |
| A new HTTP field | Add it to `JobSearchRequest`, forward it explicitly |
| A new source | A provider-layer change (`job-search-provider`), not this skill |
| A ranking change | `backend/domain/job_prescore.py`; keep `prescore_title` LLM-free |
| A provider answers 429 | Do not retry faster; surface `JobsErrorKind = "throttled"` |

## Execution Steps

1. Read the matching `odd/tasks/*.md` incl. `## Log`; quote the user's request.
2. Contract first (`backend/schemas/job_models.py`), then the router (scope, validation, forwarding).
3. Then the service: cache and stale semantics, filters, pre-score placement; then the UI.
4. Add tests mirroring the `backend/tests/test_jobs*` and `test_job_*` suites, then run `python -m pytest -q`.

## Output Contract

Return:
- The contract, router, service, domain, and frontend files touched, plus each changed endpoint's scope.
- Whether the list path still costs 0 LLM calls, and any pending decision.

## References

- `references/job-search-feature.md` — endpoint contract, cache and stale matrix, error map, provider boundary, pending decisions.
- `assets/job-search-feature.md` — request model, hook, test stubs.
