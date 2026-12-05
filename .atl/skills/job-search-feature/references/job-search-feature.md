# Job-search feature reference

The feature layer owns what the user asked for, what it costs, how it ranks, what it stores, and what it shows. The provider layer owns how one board is fetched and parsed.

## Endpoint contract

| Endpoint | Scope | Notes |
| --- | --- | --- |
| `POST /api/jobs/search` | `jobs-search` (`jobs_router.py:247`) | forwards only the requested fields (`:271`) |
| `GET /api/jobs/{job_id}` | `jobs-detail` (`:425`) | detail is a scarce resource; see the provider skill |
| `GET /api/jobs/{job_id}/cv` | `jobs-cv` (`:436`) | |
| `POST /api/jobs/match` | `jobs-match` (`:473`) | one LLM call (`job_match_service.py:57`) |
| read-only scopes | `_READ_ONLY_LIMIT` = "60/minute" (`:93`) | |
| `/jobs/saved-searches` | — | declared **before** `/jobs/{job_id}` (`:262-264`) |

`sort=match` without a CV is 422 (`:262`). A provider that refuses is 503 with the real cause, never an empty result (`:18-20`).

## Service internals

`backend/application/services/job_search_service.py`:

| Concern | Line |
| --- | --- |
| `JobSearchService` | `:265` |
| merge and dedup | `:234`, `:250` |
| page cache | `:290` |
| detail cache | `:294` |
| global TTL | `:279` |
| filters | `:662` |
| pre-score, after the cache lookup | `:623` |

The pre-score order matters: the cache is consulted first, so a re-rank of the same page costs no provider request (`:623`).

## Pre-score rules

`backend/domain/job_prescore.py`:

- `:42` "A component that *cannot be scored* contributes ``None`` and its weight is **redistributed**" — never counted as a zero (see also `:44-50` and the denominator at `:52-56`).
- `:87-98` weights: requirements 0.60, criteria 0.25, title 0.15.
- `:112-114` "less" (the CSS preprocessor) is deliberately not in the list: "in a job posting 'less than three years of experience' is far more common than the preprocessor, and a false requirement shows up as a gap the user did not ask for".
- `:175-176` "The lookarounds are not word boundaries: a skill may end with a symbol ('c++', 'ci/cd') and then there is no word boundary."

The deep match is a different layer: `backend/domain/job_match.py` and `backend/application/services/job_match_service.py:43,57`.

## State

| Piece | Where | Rule |
| --- | --- | --- |
| CV text store | `backend/application/services/cv_text_store.py:22-23` | TTL 1800 s, max 50 entries |
| Saved searches | `backend/application/services/saved_search_store.py:46,60,88` | SQLite only; tables at `:46` and `:60` |
| Alerts | `backend/application/services/job_alert_service.py:40,59` | poll floor 3600 s, survives a restart (`:273`) |
| Never exposed | `job_alert_service.py:169` | `poll_all()` stays internal (rationale `odd/tasks/job-search.md:96` L32) |

## Error to UI map

| Backend | Frontend |
| --- | --- |
| 422 invalid input | `JobsErrorKind = "invalid"` |
| 503 provider throttled | `JobsErrorKind = "throttled"` (`frontend/src/hooks/useJobSearch.ts:84`) |
| 503 provider failed | `JobsErrorKind = "failed"` |

The frontend files: `frontend/src/lib/jobsApi.ts`, `frontend/src/hooks/useJobSearch.ts:32`, `frontend/src/components/Vacantes*.tsx`, `frontend/src/types/jobs.ts`.

## Feature to provider boundary

| Layer | Owns | Symbols |
| --- | --- | --- |
| Provider | one source's fetch and parse | `backend/ports/job_search.py:19`, `backend/adapters/jobs/factory.py:64,76`, `backend/adapters/jobs/*_provider.py`, `backend/tests/fixtures/*.json` |
| Feature | the request contract, the cost, the ranking, the state, the presentation | `backend/routes/jobs_router.py:224`, `backend/application/rate_limit.py:75`, `backend/application/services/job_search_service.py:265`, `backend/domain/job_prescore.py:437`, `job_match_service.py:43`, `cv_text_store.py:26`, `saved_search_store.py:88`, `job_alert_service.py:59`, `backend/schemas/job_models.py`, and the frontend jobs files |

One sentence: the provider owns one source's fetch and parse; the feature owns the request, the cost, the ranking, the state, and the presentation. See the `job-search-provider` skill for the provider half.

## Pending human decisions

`odd/tasks/job-search-improvements.md:80` — "**T8 — Needs a human decision (new dependency or paid key)**":

- `:82` #6 TLS fingerprint via `curl_cffi` (adds a dependency).
- `:85` #8 IDF-weighted ranking via `rank-bm25`/`bm25s`, or `rapidfuzz` with an alias table (adds a dependency).

A skill must stop and ask here. It must not add those packages, must not add a paid key, and must not change `DEFAULT_PROVIDERS`.

Already decided by the user: the weighted pre-score and the second provider (`odd/tasks/job-search.md:133` L37 "como recomiendes o veas mejor", `:135` L51 SerpApi opt-in only, `:136` L41).

`odd/tasks/job-search-improvements.md` has **no `## Log`** section — NOT FOUND; its sections are "What the reference projects do" and "Actionable improvements, ranked".

## The original request

`odd/tasks/job-search.md:84` (L1, verbatim): "actualmente tengo este proyecto, que sería para crear cvs de forma dinamica segun la solicitud de vacante o el rq escrito en el campo texto, tambien permite editar el yaml y diversas formas de generación del documento, ahora me gustaría crear un nuevo apartado en una nueva rama para realizar el proceso de analizar vacantes en linkedin por ejemplo las más recientes, es decir busco desarrollador de software y pongo cali, valle del cuuca me muestra las vacantes más recientes ejemplo subidas haces 5 minutos hace 10 min hace 1 hora se podría hacer? tocaría crear un bot para analizar linkedin o que se podría hacer? que recomiendas iniciar una planeación antes de implementar algo"
