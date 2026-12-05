---
name: domain-tailoring
description: "Trigger: add a CV domain, add a recruiting or psychology profile, domain_game, change the master prompt, skill taxonomy per domain, force_language, translate to Spanish. Add or change a tailoring domain without breaking the tech baseline."
license: Apache-2.0
metadata:
  author: "JOspitia"
  version: "1.0"
---

## Activation Contract

Activate when adding a CV domain or profile, changing prompt wording, taxonomy, section labels, or a language override.

## Hard Rules

1. Keep `DEFAULT_GAME = "tech"` + the unknown-name fallback. — `backend/domain_games/__init__.py:39,54`
2. Never patch the master prompt ad hoc. — `odd/tasks/next-up-roadmap.md:24`
3. Keep the tech prompt stable; T8 anchors stay green. — `odd/tasks/multi-domain-tailoring.md:88`
4. New domain = one file + registration + allow-lists. — `backend/domain_games/__init__.py:36,43-47`
5. Implement the whole `DomainGame` contract in ES and EN. — `backend/domain_games/_base.py:36-61`
6. ES **and** EN vocabulary per domain; taxonomies differ. — `backend/tests/test_domain_routing.py:195,270`
7. Audit in the domain's language; inject `skill_taxonomy_es`. — `backend/domain/audit_prompts.py:211,216`
8. Unknown `domain_game` → 422 at the route. — `backend/routes/audit_router.py:53-59`
9. Symmetric language override: target **and** source. — `odd/tasks/next-up-roadmap.md:28-33`
10. Roadmap NO-haves stand; no `main.py` rewrite, no new providers, no auth. — `odd/tasks/next-up-roadmap.md:78-88`

## Decision Gates

| Situation | Action |
| --- | --- |
| New domain | New `domain_games/<name>.py` subclassing `DomainGame`; register it |
| Prompt wording | Edit that game's `strict_rules_block`/`narrative_patterns` |
| Tech output changed | Regression: the T8 anchor guard must still pass |
| Foreign tool in the audit | Add the game's seeds and taxonomy in `audit_prompts.py` |
| Spanish output | `force_language="es"` + the symmetric override (rule 9) |
| Language other than ES/EN | Add the `_es`/`_en` pairs for every game |
| Unknown `domain_game` | 422 at the route; no internal fallback |
| Roadmap item vs refactor | The roadmap wins; "no tocar" items stay |

## Execution Steps

1. Confirm it is a **domain** task, not language, UI, or provider.
2. Read `backend/domain_games/_base.py` + one game (`tech.py:171-198`).
3. Copy `assets/domain-game-template.py`; fill every attribute in ES/EN.
4. Register in `GAMES`; add the key to `ALLOWED_GAMES`.
5. Extend `_AUDIT_SEEDS` and the taxonomy injection in `audit_prompts.py`.
6. Add tests to `backend/tests/test_domain_routing.py`: contract, taxonomy, anchors.
7. Run `python -m pytest -q`; the tech anchors stay green.
8. Update the README "Supported Domains" and the endpoint contract.

## Output Contract

Return:
- The game file, registry entry, allow-lists.
- The ES and EN vocabulary added, how it differs from `tech`.
- The test command and result; tech anchors stayed green.
- Any prompt wording moved, with old/new location.

## References

- `references/domain-registry.md` — contract table, skeleton, T8 guard.
- `assets/domain-game-template.py` — a complete game in ES and EN.
