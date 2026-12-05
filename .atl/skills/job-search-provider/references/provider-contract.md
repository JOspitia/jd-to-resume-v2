# Provider contract reference

Factual map of the job-provider stack in this repo. Every line number below was read from the tree; re-verify before relying on it after refactors.

## 1. Protocol

`backend/ports/job_search.py` — runtime-checkable `Protocol`, not an ABC:

- `:17` `@runtime_checkable`
- `:18` `class JobSearchProvider(Protocol):`
- `:21` `provider_name: str` — identifier of the source, copied into every `JobPosting.source`.
- `:24` `def search(self, query: JobQuery) -> list[JobPosting]:` — an empty list means "no results", never "no data available"; the latter must raise `JobSearchError`.
- `:30` `def get_detail(self, job_id: str) -> JobPosting | None:`

## 2. Payloads

`backend/domain/job_posting.py`:

- `JobQuery` `:29` (frozen dataclass): `keywords: str` `:37`, `location: str | None = None` `:38`, `freshness_seconds: int | None = None` `:39`, `start: int = 0` `:40`. Validation `:44-48`: keywords must not be empty, freshness must be positive seconds, start must be zero or greater.
- `JobPosting` `:52` (frozen dataclass): `id` `:61`, `title` `:62`, `company` `:63`, `location` `:64`, `url` `:65`, `source` `:66`, `age_text: str | None` `:67`, `posted_at: datetime | None` `:68`, `description: str | None` `:69`, `criteria: dict[str, str]` `:70`, `applicants_text: str | None` `:71`.

## 3. Errors

`backend/domain/job_posting.py:16` `class JobSearchError(RuntimeError)`; `:20` `class JobSearchThrottled(JobSearchError)` — "Callers are expected to back off and serve a cached or fallback result instead of retrying immediately."

## 4. Registration

`backend/adapters/jobs/factory.py` — an `if/elif` chain over a comma-separated env list, not a registry dict:

- `:53-58` name constants (`linkedin_guest`, `computrabajo`, `magneto`, `getonboard`, `buscotrabajo`, `serpapi`).
- `:61` `DEFAULT_PROVIDERS: tuple[str, ...]`.
- `:70` `def build_job_search_providers() -> list[JobSearchProvider]:`
- `:72` `if os.getenv("JOB_SEARCH_ENABLED", "1") == "0": return []`
- `:75-76` `JOB_SEARCH_PROVIDERS` comma list, else `DEFAULT_PROVIDERS`.
- `:78-88` the chain; unknown names are ignored (`:10-15` — "a typo cannot take the endpoint down").
- `:89-94` key-gated providers are not built at all without their key.
- Composed in `backend/main.py:212-228` — `_job_search_service = JobSearchService(build_job_search_providers(), cache_ttl_seconds=_jobs_cache_ttl)`.

`backend/adapters/jobs/__init__.py:5-13` currently exports only three providers; `computrabajo`, `magneto`, and `getonboard` are missing even though `docs/research-vacancy-sources.md:361` requires the export.

## 5. Ask semantics

`backend/application/services/job_search_service.py`:

- `:387` `for provider in self._providers:` — sequential, not concurrent (no `gather`/`TaskGroup` in the file).
- `:406-411` hourly budget exhausted → the provider is not asked at all.
- `:414` `raw = list(provider.search(replace(query, start=offset)))`
- `:415-418` `JobSearchThrottled`/`JobSearchError` are caught, recorded, and the loop continues — one failing provider never fails the search.
- `:439-441` the provider offset advances by what it delivered; a provider that delivers nothing stays where it was.
- `:444-457` when every provider failed, serve the cached entry (`stale=not entry_is_fresh`), else raise the last error, else `JobSearchError("No job search provider answered the search: ...")`.
- `:243-262` round-robin merge, `:224-241` dedup by normalized URL (fallback title+company), first occurrence wins. Deduplication is service-side and provider-agnostic.

Per-source timeout lives in the adapter, not the service: `DEFAULT_TIMEOUT_SECONDS = 15.0` and `DEFAULT_BUDGET_SECONDS = 20.0` in every provider (`buscotrabajo_provider.py:123/:130`, `computrabajo:74/:81`, `getonboard:88/:91`, `linkedin_guest:88/:95`, `magneto:101/:104`, `serpapi:120/:127`).

## 6. Rate limits and budgets

- HTTP per-IP limiter: `backend/application/rate_limit.py` — `_RL_HITS` `:47`, `_parse_rate` `:55` (`"<N>/<minute|second|hour>"`), `enforce_rate_limit` `:71`, default `"5/minute"` `:89`, raises 429 `:110`. Scopes in `backend/routes/jobs_router.py:247/311/403/425/436/473`. Known mismatch: the docstring `:31` says `RATE_LIMIT_ENABLED` while the code `:52` reads `RATELIMIT_ENABLED`.
- Per-provider search quota: `job_search_service.py:139` `BUDGET_WINDOW_SECONDS = 3600.0`, `:406` reads `max_searches_per_hour`, state at `:296/:547/:556`. Declared values: `buscotrabajo` 10/h, `serpapi` 20/h, `linkedin_guest`/`magneto`/`getonboard` `None`.
- Detail budget: `job_search_service.py:714` reads `detail_fetch_budget`; every provider declares `0`, so detail is never fetched for a whole list.

## 7. Cache

In-memory dicts on the service (`job_search_service.py:290-294`): `_page_cache`, `_merged`, `_detail_cache`.

- Page key `:145` `(provider_name, keywords, location, freshness_seconds, offset)`, composed `:391-397`.
- Query key `:142` `(keywords, location, freshness)` — the CV text is deliberately not part of it (`:97-99`), so ranking never costs another provider request.
- TTL: global `cache_ttl_seconds: float = 300.0` `:274` (env `JOBS_CACHE_TTL_SECONDS`, `main.py:224-226`), per-provider override `:536-544` via `getattr(provider, "cache_ttl_seconds", None)`.
- The per-provider limit `:401-403` applies after the cache lookup.

## 8. Ranking inputs

`backend/domain/job_prescore.py:437`:

```python
def prescore_title(
    title: str,
    cv_text: str,
    *,
    criteria: Mapping[str, str] | None = None,
    description: str | None = None,
) -> Prescore:
```

Weights `:87-92`: requirements 0.60, criteria 0.25, title 0.15. The service calls it with the provider-supplied fields at `job_search_service.py:629-635` (`posting.title`, `posting.criteria`, `posting.description`), uses it as a cheap pre-pass at `:763-766`, and orders by `(-prescores[index].score, _recency_key(...))` at `:643` when `sort == SORT_MATCH`.

`criteria` keys seen in the wild (reuse these spellings): `Salario`, `Tipo de contrato`, `Tecnologías`, `Requisitos`, `Experiencia`, `Categoría`, `Jornada`, `Origen`, `Enlace original`, `Modalidad`, `Empresa`.

## 9. Normalization helpers

| Helper | Location | Owner |
| --- | --- | --- |
| `resolve_freshness_bucket` | `backend/domain/job_freshness.py:41` (buckets `:29-35`) | provider, when mapping to board windows |
| `parse_relative_age` | `backend/domain/relative_age.py:83` | provider |
| `parse_cop_salary` / `format_cop_salary` / `normalize_contract` | `backend/domain/job_salary.py:126/168/183` | provider |
| `detect_modality` | `backend/domain/job_modality.py:64` | service (`job_search_service.py:115/654`) |
| `detect_posting_language` | `backend/domain/job_language.py:73` | service (`job_search_service.py:114/650`) |
| `prescore_title` | `backend/domain/job_prescore.py:437` | service |
| dedup and URL normalization | `job_search_service.py:206/214/224` | service |

## 10. Traps, quoted from the code

- `getonboard_provider.py:148` — "Whole words and not substrings: \"cali\" is a substring of \"mexicali\", so a substring match made a job in Mexicali, Mexico look like a job in Cali." (regression test `backend/tests/test_getonboard_provider.py:460-461`).
- `job_prescore.py:175-176` — "The lookarounds are not word boundaries: a skill may end with a symbol (\"c++\", \"ci/cd\") and then there is no word boundary."
- `job_prescore.py:112-114` — "\"less\" (the CSS preprocessor) is not in the list: in a job posting \"less than three years of experience\" is far more common than the preprocessor, and a false requirement shows up as a gap the user did not ask for."
- `job_prescore.py:44-50` — "A component that *cannot be scored* contributes `None` ... It is never counted as a zero"; the requirements weight stays in the denominator (`:52-56`).
- `job_posting.py:56-58` — an unknown date "stays `None` ... so that an unknown date is never mistaken for a recent one".
- `buscotrabajo_provider.py:298-300` — "The API answers the exhausted free sample with a body that names the reason, even when it answers with a status of success: that answer is a throttle, not an empty list."
- `serpapi_provider.py:67-70` — "The 429 of SerpApi means the quota of the month is gone, not that a burst tripped a limit: a retry two seconds later would spend another credit and fail the same way."
- `job_search_service.py:61-62` — "LinkedIn answers 429 on the *third* detail call after a thirty-posting search, while Computrabajo does not throttle at all. So the detail is never fetched for a whole list."
- `computrabajo_provider.py:23-24` — "The search page carries no pagination parameter and no freshness filter".
- `getonboard_provider.py:27-31` — "The query parameters of the feed are ignored ... the provider therefore fetches the feed once and filters it in memory".
- `buscotrabajo_provider.py:41-48` — "The boards the aggregator carries require the attribution and the link to their own posting"; `getonboard_provider.py:37-41` requires crediting Get on Board.
- `docs/research-vacancy-sources.md:360-361` — "Lo que no exista, queda en `None` — **no se inventa**"; `:362` — "El 429 **no** se reintenta dentro del proveedor"; `:364` — "Fallar rápido".

## 11. Env vars

| Var | Read at | Default and missing-key behavior |
| --- | --- | --- |
| `JOB_SEARCH_ENABLED` | `factory.py:72` | `"1"`; `"0"` returns no providers |
| `JOB_SEARCH_PROVIDERS` | `factory.py:75` | default chain; unknown names ignored |
| `SERPAPI_API_KEY` | `serpapi_provider.py:108/377/379-384` | factory does not build the provider without it, so the `ValueError` never fires in production |
| `JOBS_CACHE_TTL_SECONDS` | `main.py:224` | `300` |
| `JOB_SEARCH_PER_PROVIDER_LIMIT` | `job_search_service.py:136` | `25`; invalid values ignored |
| `RATE_LIMIT_DEFAULT` / `RATELIMIT_ENABLED` | `rate_limit.py:89` / `:52` | `"5/minute"` / `"1"` |

Base URLs are module constants (`buscotrabajo_provider.py:98`, `serpapi_provider.py:103`), not env vars. The README env table is `README.md:868-870`.

## 12. Tests

- Layout: `backend/tests/test_<provider>_provider.py`, fixtures in `backend/tests/fixtures/` (`serpapi_google_jobs.json`, `buscotrabajo_jobs.json`, `magneto_search.html`, `linkedin_guest_search.html`, `linkedin_guest_detail.html`, `getonboard_feed.xml`, `computrabajo_search.html`, `computrabajo_detail.html`).
- Pattern: offline, injected `fetch`. `backend/tests/test_buscotrabajo_provider.py:33` fixture path, `:43-56` `RecordingFetch`, `:104-112` provider factory injecting `fetch`/`now`/`sleep`.
- Asserted cases: URL and params, normalization to `JobPosting`, 429 → `JobSearchThrottled` (`:385-410`), 500 → `JobSearchError` (`:413-419`), `URLError` (`:422-426`), non-JSON body (`:429-433`).
- Wiring tests: `backend/tests/test_job_search_factory.py` — default chain `:25-53`, serpapi without key `:56-66`, unknown names ignored `:142-148`, per-provider TTL and budget `:150-181`, endpoint registration `:183-190`.
- Command from the repo root: `python -m pytest -q`. `pyproject.toml` sets `testpaths = ["backend/tests"]`, `addopts = "-ra -q --ignore=backend/tests/test_yaml_endpoints.py"`, `asyncio_mode = "auto"`. In Docker the cwd is `backend/`, so the path differs. There is no CI configuration.

## 13. Doc drift

`README.md:351` and `docs/research-vacancy-sources.md:426` still describe the chain as "el primero que responde gana", while the code merges every provider (`factory.py:31-38`, `job_search_service.py:5-19`). Fix the prose in the same change that touches the behavior.
