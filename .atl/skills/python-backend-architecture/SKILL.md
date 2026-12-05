---
name: python-backend-architecture
description: "Trigger: add backend endpoint, where does this code go, hexagonal ports and adapters, new LLM provider, backend error to HTTP, backend pytest, backend prints. Place and test Python code in this FastAPI backend without breaking the ports-and-adapters layering."
license: Apache-2.0
metadata:
  author: "JOspitia"
  version: "1.0"
---

## Activation Contract

Activate when adding or changing backend code: endpoints, services, domain rules, integrations, tests, or logging. Not for frontend or YAML work.

## Hard Rules

1. `backend/domain/` imports nothing from `adapters/`, `application/`, or `ports/`. — `odd/tasks/refactor-main-py.md:122`
2. `application/` and `routes/` never import `adapters/`; they get a port injected. — `odd/tasks/refactor-main-py.md:378`
3. Every external dependency is a `typing.Protocol` in `backend/ports/`, `@runtime_checkable`. — `backend/ports/llm_provider.py:19`
4. Pick the implementation in an `adapters/*/factory.py` from env vars, never in a route. — `backend/adapters/llm/factory.py:41`
5. Cascade and fallback policy stay in the application layer. — `backend/ports/llm_provider.py:14-16`
6. Dataclasses for value objects, `TypedDict` for the LLM payload, Pydantic only at the HTTP edge. — `backend/domain/entities.py:87`
7. Domain errors subclass `RuntimeError`; only the router turns them into `HTTPException`. — `backend/domain/job_posting.py:16`
8. Never report a provider failure as an empty result. — `backend/routes/jobs_router.py:18-20`
9. Keep `print()` ASCII on Windows. — `.atl/skills/no-emojis-windows-backend/SKILL.md`
10. Follow the typing style of the file you edit; both `Optional[str]` and `str | None` exist. — `backend/domain/entities.py:127`

## Decision Gates

| Situation | Action |
| --- | --- |
| New HTTP endpoint | `build_*_router(deps)` in `backend/routes/`, registered in `main.py`; logic in `application/services/` |
| New external API | Port Protocol → adapter → factory → inject into the service |
| New business rule | `backend/domain/` as a pure function; Pydantic only for payloads |
| Something raises | Catch in the router, raise `HTTPException` (503, 404, 422) |

## Execution Steps

1. Find the seam: rule → `domain/`; orchestration → `application/services/`; HTTP → `routes/`; I/O → `adapters/`; interface → `ports/`. Extend an existing port first.
2. Implement, wire the adapter in its factory, inject it in the `main.py` root.
3. Add a test under `backend/tests/` with a fake provider, never a live call.
4. Run `python -m pytest -q`, then `grep -rn "from adapters" backend/application backend/routes` ; fix any violation you introduced.
5. Report the diff as a layer move; do not merge if the suite fails. — `odd/tasks/refactor-main-py.md:545`

## Output Contract

Return:
- The layer of every touched file and why, plus the port and factory touched.
- The test command with its result, and any architecture violation with `path:line`.

## References

- `references/architecture-map.md` — layer graph, import matrix, port catalogue, error-to-HTTP table, gaps.
- `assets/backend-skeletons.md` — Protocol, adapter, router-factory, test skeletons.
