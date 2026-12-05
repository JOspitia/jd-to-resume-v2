---
name: ats-output-integrity
description: "Trigger: ats score is wrong, audit suggests tech keywords on an HR CV, LinkedIn URL broken in the PDF, photo breaks the header, fit to one page does nothing, RenderCV not used, verify the PDF text layer. Keep the ATS output correct: a domain-aware audit and a PDF text layer a parser can read."
license: Apache-2.0
metadata:
  author: "JOspitia"
  version: "1.0"
---

## Activation Contract

Activate when the ATS audit, the PDF text layer, the header or contact line, or a silent renderer fallback is wrong. Not for the YAML artifact (`yaml-artifact-pipeline`) or the domain registry (`domain-tailoring`).

## Hard Rules

1. Always send `domain_game` on every ATS or audit request. — `frontend/src/hooks/useAudit.ts:125`
2. Reject an unknown game at the request edge with 422; `get_game()`'s fallback is internal-only. — `backend/routes/audit_router.py:53-59`
3. Inject the game's own taxonomy into the audit prompt. — `backend/domain/audit_prompts.py:216`
4. Print profile URLs as full visible text, HTML-escaped. — `backend/adapters/renderer/playwright_html_adapter.py:34`
5. Keep profile URLs on their own full-width line, never with the photo. — `backend/templates/classic.html.j2:22-33`
6. Lay the links out with flex, `nowrap` per link and a `::after` separator, not `inline-block`. — `backend/templates/classic.html.j2:36-46`
7. Forward `fit_single_page` into the converter. — `backend/render_service.py:200,460`
8. Verify the layout in **print** media at 554pt, never on screen. — `odd/tasks/ats-header-integrity.md:96`
9. Run the URL-fragmentation canary after every Playwright render. — `backend/adapters/renderer/playwright_html_adapter.py:78`. The RenderCV branch does not call it.

## Decision Gates

| Situation | Action |
| --- | --- |
| A new template or theme | Re-run the canary and the print-media 554pt check |
| Header or profile markup changes | Keep URLs out of the photo row; re-measure the contact line |
| A new audit entry point | It must accept and forward `domain_game` |
| Audit prompt wording changes | Keep the game's taxonomy and the cross-domain prohibition (`backend/domain/audit_prompts.py:222`) |
| A renderer raises | Verify the fallback does not change the artifact |
| A photo is present | The contact line must stay wide, or the URLs move |
| A new keyword list | From `game.skill_taxonomy_es`, never a tech-only list |

## Execution Steps

1. Locate the entry point: the audit request, the renderer, or the template.
2. Assert the request carries `domain_game` and `get_game` resolves it.
3. Assert the audit prompt receives the game's taxonomy.
4. Render.
5. Extract the text layer with PyMuPDF; assert each URL appears whole.
6. Assert the layout in print media at 554pt.
7. Run the canary and report whether it fired.

## Output Contract

Return:
- The entry point, renderer, and template.
- Whether `domain_game` reached the prompt, and which taxonomy.
- The extracted URLs, verbatim.
- Whether the print-media check and the canary passed.

## References

- `references/ats-output-integrity.md` — invariants, domain-game table, canary, tests.
- `assets/ats-output-integrity.md` — text-layer extraction, print harness.
