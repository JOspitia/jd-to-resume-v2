# Architecture map

The backend was migrated from a monolith to ports and adapters (`odd/tasks/refactor-main-py.md`). This file describes the code as it is **today**, plus the gaps between the doc and the code.

## Layers and import matrix

| Layer | Path | May import | Must not import |
| --- | --- | --- | --- |
| Domain | `backend/domain/` | stdlib only | `adapters/`, `application/`, `ports/`, `routes/` |
| Ports | `backend/ports/` | stdlib, `domain/` | `adapters/`, `application/` |
| Adapters | `backend/adapters/<family>/` | `domain/`, `ports/` | `application/`, `routes/` |
| Application | `backend/application/services/` | `domain/`, `ports/` | `adapters/` |
| HTTP | `backend/routes/` | `domain/`, `ports/`, `application/` | `adapters/` |
| Schemas | `backend/schemas/` | `domain/` | `application/`, `adapters/` |
| Composition root | `backend/main.py` | everything | — |

Golden rule, `odd/tasks/refactor-main-py.md:122`: "Regla de oro: este paquete no puede importar de `adapters/`, `application/`, ni `ports/`. Si lo hace, se rompió la arquitectura."

Injection rule, `odd/tasks/refactor-main-py.md:378`: "application/ y routes/ nunca importan de adapters/ directamente. Reciben ports por inyección."

## Port catalogue

| Port | File | Family |
| --- | --- | --- |
| `LLMProvider` | `backend/ports/llm_provider.py:23` | LLM |
| `PDFRenderer` | `backend/ports/pdf_renderer.py` | renderer |
| `ResumeParser` | `backend/ports/resume_parser.py` | parser |
| `LinkedInScraper` | `backend/ports/linkedin_scraper.py` | LinkedIn |
| `ResumeStorage` | `backend/ports/resume_storage.py` | storage |
| `JobSearchProvider` | `backend/ports/job_search.py:18` | job boards |

Every port is a `typing.Protocol` marked `@runtime_checkable` — `backend/ports/llm_provider.py:19,23`. The foundation test asserts that shape: `backend/tests/test_hexagonal_foundation.py` (`_is_runtime_protocol`).

Factories pick the implementation from env vars: `backend/adapters/llm/factory.py:41` (`os.getenv("LLM_PROVIDER", "gemini")`), `backend/adapters/jobs/factory.py:70` (`build_job_search_providers`), `backend/adapters/renderer/factory.py:26` (`build_pdf_renderer(theme)`).

Cascade policy lives above the adapters, `backend/ports/llm_provider.py:14-16`: "The cascade / fallback between providers lives in the application layer (application.services.llm_orchestrator), not in the adapters themselves."

## Value objects and typing

| Shape | Use it for | Evidence |
| --- | --- | --- |
| `TypedDict` | The dict the LLM returns | `backend/domain/entities.py:87` `class Resume(TypedDict, total=False)` — "the LLM returns a JSON dict… TypedDict gives editor/type-checker support while keeping the runtime representation zero-cost" (`entities.py:7-12`) |
| frozen dataclass | Domain value objects | `backend/domain/entities.py:116` `JobDescription`, `:132`, `:163` |
| Pydantic `BaseModel` | HTTP request/response only | `backend/schemas/api_models.py:16` `GeminiResumeOutput`; `odd/tasks/refactor-main-py.md:120` "schemas/ — Pydantic (HTTP boundary only, NO domain)" |

Typing style is mixed and must stay that way per file: `Optional[str]` at `backend/domain/entities.py:127` and `backend/ports/pdf_renderer.py:31`, `str | None` at `backend/domain/job_posting.py:38` and `backend/ports/llm_provider.py:36`.

Signature style: keyword-only arguments after `*` (`complete(self, prompt: str, *, model: str | None = None)`), `-> None` for writers, `@runtime_checkable` on protocols.

## Errors to HTTP status

| Error | Raised in | Router outcome | Evidence |
| --- | --- | --- | --- |
| `JobSearchError` | `backend/domain/job_posting.py:16` | 503 with the real cause | `backend/routes/jobs_router.py:295-296` |
| `JobSearchThrottled` | `backend/domain/job_posting.py:20` | 503, never retried inside the provider | `backend/routes/jobs_router.py:295` |
| Invalid `domain_game` | route validation | 422 | `backend/routes/audit_router.py:53-59` |
| Missing job | service | 404 | `jobs_router.py` |
| Invalid input | route | 422 | `jobs_router.py` |

`backend/domain/job_posting.py:17` — "The message must name the cause." `backend/routes/jobs_router.py:18-20` — "A provider that refuses is reported as 503 with the real cause, never as an empty result: an empty list would read as 'there are no vacancies'."

## Live conventions

- Imports: `from __future__ import annotations` in roughly 80 modules; absolute imports rooted at `backend/` (`from domain.entities import Resume`, `backend/ports/pdf_renderer.py:14`). Ruff isort is enabled — `pyproject.toml:18` `select = ["E","F","W","I","B","UP"]`.
- Errors: domain exceptions subclass `RuntimeError`; routers catch and re-raise as `HTTPException(status_code=…, detail=str(exc)) from exc`.
- Tests: module docstring explaining the scope, class-grouped `Test*` classes and bare `test_*` functions, `pytest.raises`, `tmp_path`, fake providers (`backend/tests/test_job_search_service.py:50` `class FakeProvider`).
- Composition root: `backend/main.py` builds adapters → services → `app.include_router(build_*_router(...))` (`main.py:150-151,180-181`).
- Logging: `print("[INFO] …")` with ASCII tags only.

## Known gaps between the doc and the code

Report these, do not silently "fix" them inside an unrelated change.

1. `application/` and `routes/` still import adapters: `backend/application/services/generation_service.py:58,62`, `backend/routes/cover_letter_router.py:104`, `backend/routes/yaml_editor_router.py:158` — violates `refactor-main-py.md:378`.
2. There is no `application/use_cases/`; the doc's `generate_resume.py` / `analyze_ats.py` / `repair_yaml.py` became `application/services/*_service.py`. `backend/yaml_helpers.py` stayed top-level instead of moving to `domain/`.
3. `backend/main.py` is 358 lines, not the "≤ 100" the doc proposes (`refactor-main-py.md:499`).
4. Emoji prints remain: `backend/render_service.py:484`, `backend/application/services/linkedin_service.py:133`, `backend/application/services/generation_service.py:552`, `backend/adapters/linkedin/playwright_auth_adapter.py:172` — they contradict the ASCII rule of `no-emojis-windows-backend`.
5. `backend/adapters/linkedin/playwright_auth_adapter.py` does not match the doc's `playwright_adapter.py`.

## Explicit non-goals from the refactor doc

`odd/tasks/refactor-main-py.md:516-522`: no DI container ("Overkill. main.py:create_app() es el composition root"), no moving `domain_games/` into `domain/` (`:521`), no making every adapter async (PyMuPDF is sync), no `tests/conftest.py` to rescue the broken `test_yaml_endpoints.py`, no TestClient end-to-end in that PR.
