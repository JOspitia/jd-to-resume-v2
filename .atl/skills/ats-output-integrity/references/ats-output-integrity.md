# ATS output integrity reference

Both source documents share one root class: **a silent fallback silently changed the artifact** — `get_game(None)` became tech, and a `TypeError` pushed every RenderCV render onto the Playwright fallback. The method that catches both: assert on the extracted text and on the prompt, never on the UI.

## Invariant catalogue

| Invariant | Code | Tests today |
| --- | --- | --- |
| The compact header reaches the converter (`fit_single_page`) | `backend/render_service.py:200,420-421,457-460`; `backend/application/services/generation_service.py:726-731` | **MISSING** — `fit_single_page` appears in `backend/tests` only as a stub (`test_hexagonal_foundation.py:144`) and in `test_yaml_endpoints.py:189` |
| Profile URLs are full visible text | `backend/adapters/renderer/playwright_html_adapter.py:34-64`; `backend/templates/classic.html.j2:105-108` | `backend/tests/test_renderers.py:55-101` `TestAtsLinkLabel` (12 tests, including `:92` `test_label_is_html_escaped`) |
| The photo must not fragment the URLs | `backend/templates/classic.html.j2:22-46` (`.profile-links`), `:50-54` (`.header-row .photo`) | `test_renderers.py:259-276` `TestCheckProfileUrlsNotFragmented` — only two "does not raise" tests; **no test asserts that a URL survives extraction** |
| The canary runs after each render | `playwright_html_adapter.py:226`, `generation_service.py:767`, `routes/yaml_editor_router.py:188` | **MISSING** — no test asserts the canary fires |
| The audit uses the active profile, not tech | `backend/domain_games/__init__.py:36,54`; `backend/routes/audit_router.py:46,53,79`; `backend/domain/audit_prompts.py:216,222`; `frontend/src/hooks/useAudit.ts:125` | `backend/tests/test_domain_routing.py:316` `test_unknown_or_empty_game_falls_back_to_tech`; `backend/tests/test_audit_prompts.py:212`; `backend/tests/test_analyze_ats_endpoint_e2e.py:135` (invalid game → 422). **MISSING**: a test that a **valid** game reaches the audit prompt |

## Domain-game propagation

| Hop | Where | Rule |
| --- | --- | --- |
| UI → request | `frontend/src/hooks/useAudit.ts:117-125` | append `domain_game` to the FormData whenever one is selected |
| Route → service | `backend/routes/audit_router.py:46,53` | validate the key, 422 on an unknown one |
| Service → prompt | `backend/domain/audit_prompts.py:211,216` | inject `game.skill_taxonomy_es` and the game seeds |
| Prompt | `backend/domain/audit_prompts.py:222` | keep the cross-domain prohibition |
| Fallback | `backend/domain_games/__init__.py:54` | `get_game` falls back to tech for **internal** callers only |

## Layout invariants in the template

`backend/templates/classic.html.j2`:

- `:22-33` the contact row: the photo squeezes the run, so the layout wraps the URL at one of its hyphens.
- `:31-33` "Using inline-block plus nowrap instead made the block overflow its centred container".
- `:36-46` `.profile-links { display:flex; flex-wrap:wrap; justify-content:center; gap:0 6pt }` with `a:not(:last-child)::after { content:" |"; }`.

## The canary

`backend/adapters/renderer/playwright_html_adapter.py:78` `_check_profile_urls_not_fragmented` — it raises when a profile URL comes out fragmented. It is called at `:226`, `backend/application/services/generation_service.py:767`, and `backend/routes/yaml_editor_router.py:188`.

The RenderCV branch (`backend/application/services/generation_service.py:718-739`) does **not** call it. That is an open gap, not a documented behavior.

## Verbatim from the sources

`odd/tasks/ats-header-integrity.md:106-107`:

> "Inclusión del Enlace a LinkedIn: En el encabezado aparece la palabra 'LinkedIn' sin el hipervínculo o URL completa."
> "Fragmentación del Enlace de LinkedIn: la URL se dividió en dos líneas por espacio de margen... Un parser automatizado puede registrar el enlace roto como dos palabras separadas."

`odd/tasks/bug-audit-domain-game-missing.md:54`:

> "Aparece la siguiente novedad selecciono en profile analista de contratación, pero la validaciónd de ats me toma el de tecnología"

`odd/tasks/ats-header-integrity.md:96` (method note):

> "El bug solo aparece en **print** (554pt), que es lo que usa el PDF."

## Superseded claims

- `odd/tasks/bug-audit-domain-game-missing.md` location evidence is superseded: `frontend/src/ToolApp.tsx:207` no longer holds `handleValidateATS` (now `frontend/src/hooks/useAudit.ts:110-125`), and `/api/analyze-ats` moved from `main.py:1474` to `backend/routes/audit_router.py:40-79`. Its open **Recommendation** (`:45-49`) is still unimplemented.
- `odd/tasks/ats-header-integrity.md:88` claims the canary "corre tras cada render (ambos paths)": only the Playwright path calls it.
- The `fit_single_page` defect is fixed (`backend/render_service.py:200,460`) with **no regression test**.
