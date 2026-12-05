# Domain registry reference

The tailoring domains live in `backend/domain_games/`, deliberately **outside** `backend/domain/` — `odd/tasks/next-up-roadmap.md:521` forbids moving `domain_games/` into `domain/`.

## Files

| Path | Content |
| --- | --- |
| `backend/domain_games/_base.py:36-61` | the `DomainGame` base and its contract |
| `backend/domain_games/tech.py:171-198` | the reference implementation |
| `backend/domain_games/general.py:232` | the `general` game, added after the original doc |
| `backend/domain_games/__init__.py:36,43-47` | imports and the `GAMES` registry of instances |
| `backend/domain_games/__init__.py:39` | `DEFAULT_GAME = "tech"` |
| `backend/domain_games/__init__.py:51-57` | `get_game(name)` with the fallback to the default |

`README.md:41` — "Agregar una nueva juego (p. ej. marketing, finance, design) es un único archivo en domain_games/ registrado en __init__.py."

## The contract

| Attribute | Purpose |
| --- | --- |
| `name` | key used by the API (`domain_game`) |
| `label_es`, `label_en` | display name in the UI |
| `description_es`, `description_en` | one-line description of the profile |
| `system_intro` | the opening block of the system prompt for this domain |
| `strict_rules_block` | the numbered rules of this domain |
| `narrative_patterns` | the A/B/C/D narrative shapes of this domain |
| `skill_taxonomy_es`, `skill_taxonomy_en` | the vocabulary this domain uses |
| `section_labels_es`, `section_labels_en` | the section names of this domain |
| `headline_format_es`, `headline_format_en` | the headline shape of this domain |

Composition: `backend/application/services/generation_service.py:428-434` joins `game.system_intro` with `game.strict_rules_block`. The prompt builders that stay domain-agnostic live in `backend/domain/audit_prompts.py:188` and `backend/domain/translate_prompts.py:93`.

## The T8 guard

`odd/tasks/multi-domain-tailoring.md:88` — "la string del prompt completo para game=tech es byte-equivalente al baseline capturado en v2.5 (esto valida T1+S3)".

`odd/tasks/next-up-roadmap.md:24` — "La regla default = 'tech' + el byte-equivalence test (T8 del doc de multi-domain) son el seguro anti-regresión — no los toques."

**Reality check:** the shipped guard is *substring anchors*, not a full byte-equivalence of the whole prompt string — `backend/tests/test_domain_routing.py:96-125`. It catches the anchors moving; it does not prove the entire prompt is unchanged. Treat the doc's wording as intent and the anchors as the executable form.

## Domain vocabulary

The taxonomy is per game, and the audit injects the active one: `backend/domain/audit_prompts.py:211,216` builds "The expected skill taxonomy for this CV is: {audit_taxonomy_es}", and `:222` keeps the cross-domain prohibition.

Tests that pin it: `backend/tests/test_domain_routing.py:195` `test_skill_taxonomies_are_distinct_per_game`, `:270` `test_section_labels_differ_per_game`, `:69` `test_each_game_has_full_contract`, `:316` `test_unknown_or_empty_game_falls_back_to_tech`. `backend/tests/test_audit_prompts.py:212` pins the fallback seeds.

## Language override

`odd/tasks/next-up-roadmap.md:28-33` (S1-fix) — "Mover la lógica a una función pura `_build_language_override(target_language, source_language)` sin asumir inglés", plus "Sumar `force_language='es'` en el endpoint" and "Default de UI: ninguno. Solo aparece el botón 'Translate' si `lastOutputLanguage !== target`".

State of the code: the builder is already generic — `backend/application/services/translation_service.py:17` `build_language_override(target_language, source_language)`. The route is not: `backend/routes/generate_router.py:81` still accepts only `{"en"}`. The ES symmetry is a pending task, not a shipped feature; do not describe it as working.

## Roadmap NO-haves

`odd/tasks/next-up-roadmap.md:78-88` — no rewrite of `main.py` outside the multi-domain refactor, no more LLM providers, no multi-user or auth, no UI redesign, no cover-letter generation, no LinkedIn job-URL scraping, no public deploy or hardening, and no touching `extract_text` or `render_service` until a test fails. `:82` — "Hacerlo por separado es yak-shave."

`odd/tasks/next-up-roadmap.md:5` — "Este doc **no** es un work-unit. No tiene commit propio." It is a planning document, not a specification of shipped behavior.

## Known gaps

1. `odd/tasks/multi-domain-tailoring.md` describes three games (`tech`, `hr_recruiting`, `psychology`); the tree has four — `general` was added later (`backend/domain_games/general.py:232`, `README.md:45`).
2. The T8 guard is anchors, not full byte-equivalence (see above).
3. `force_language` symmetry is not shipped (see above).
4. `odd/tasks/bug-audit-domain-game-missing.md` — the audit silently used the tech profile because the frontend did not send `domain_game`. The frontend sends it now (`frontend/src/hooks/useAudit.ts:125`), but the doc's own open recommendation — a test asserting that a **valid** game reaches the audit prompt — is still missing.
