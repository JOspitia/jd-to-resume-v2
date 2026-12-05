---
name: frontend-ux-conventions
description: "Trigger: add a component to ToolApp, reorganize the layout, the UI feels confusing, add a form field, collapsible options, sticky Generate button, new panel in the results card, upload widget. Change the React frontend without breaking its house style or its HTTP contract."
license: Apache-2.0
metadata:
  author: "JOspitia"
  version: "1.0"
---

## Activation Contract

Activate when changing the React frontend: a component, layout, form field, collapsible, upload, or action.

## Hard Rules

1. A UX task does not change the HTTP contract: same URLs, fields, SSE. — `odd/tasks/yaml-editor-ux-refactor.md:67`
2. Business logic lives in the hooks; components presentational. — `odd/tasks/yaml-editor-ux-refactor.md:83`
3. Wrap every main-flow step in `<Section number title action>`. — `frontend/src/components/Section.tsx:60`
4. The bottom bar carries one action; the page reserves `pb-44`. — `frontend/src/components/ActionBar.tsx:59-73`
5. Secondary actions live in the success card, not the bar. — `frontend/src/components/ResultsPanel.tsx:188`
6. Collapsible state persists in `localStorage` under `jd-to-resume.advanced-options`. — `frontend/src/components/AdvancedOptions.tsx:29`
7. Keep `aria-*` on every interactive control. — `frontend/src/components/AdvancedOptions.tsx:222`
8. Upload zones are dashed drop zones with drag feedback. — `frontend/src/components/CvUploader.tsx:71-72,98`
9. Optional uploads validate by content, not extension. — `backend/photo_helpers.py:40,66-77`
10. Revoke object URLs on replace and on unmount. — `frontend/src/hooks/useProfile.ts:243-248`
11. A failed optional asset degrades to "absent". — `odd/tasks/optional-candidate-photo.md:69`

## Decision Gates

| Situation | Action |
| --- | --- |
| New step of the main flow | A new `<Section number>` plus a component |
| A new option | Advanced (collapsible) or always visible |
| A new action | The results card, not the action bar |
| A new upload | Mirror `CvUploader` (dashed zone) and `PhotoField` |
| Needs a backend field | Out of scope: split it into a backend task |
| Hook logic changes | Out of scope — `odd/tasks/yaml-editor-ux-refactor.md:96` |
| Responsive behavior | `sm:`/`md:`/`lg:` only; the grid collapses to 1 column |

## Execution Steps

1. Read `odd/tasks/*.md` **incl. `## Log`**; quote the user's request.
2. Pick the slot: `Section`, `AdvancedOptions`, `ResultsPanel`, or new.
3. Implement the component as presentational: props in, markup out.
4. Wire props from the hook; keep logic in the hook.
5. Add the `aria-*` attributes to interactive controls.
6. Check the responsive classes and `pb-44`.
7. Verify: `./node_modules/.bin/tsc --noEmit --project tsconfig.json` in `frontend/`.
8. Update the doc's `## Log` with the user quote.

## Output Contract

Return:
- The components and hooks touched, and their slot.
- HTTP contract, FormData fields, and SSE unchanged.
- The `aria-*` attributes added.
- The type-check command and its result.

## References

- `references/frontend-ux-conventions.md` — inventory, slot table, storage keys.
- `assets/frontend-ux-conventions.md` — `Section`, `ActionBar`, `AdvancedOptions`.
