# YAML contract

The YAML artifact is the boundary between the model and the renderer. Every rule here exists because a real bug shipped through it.

## Ownership map

| Concern | File |
| --- | --- |
| Serializer (form → YAML) | `frontend/src/lib/yamlFormData.ts` |
| Validator (js-yaml, strict) | `frontend/src/lib/yamlValidator.ts:22` |
| Editor state, backup, repair guards | `frontend/src/hooks/useYamlEditor.ts` |
| Editor panel and buttons | `frontend/src/components/YamlEditorPanel.tsx:275,285,295` |
| Results card and the edit CTA | `frontend/src/components/ResultsPanel.tsx:134,143,188` |
| SSE consumption | `frontend/src/hooks/useGeneration.ts:485-486` |
| Backend parse, schema, drift, repair | `backend/application/services/yaml_editor_service.py` |
| Backend dump | `backend/yaml_helpers.py:142-153` |
| HTTP surface | `backend/routes/yaml_editor_router.py:67,110,198,215,253` |
| Pipeline (SSE events) | `backend/application/services/generation_service.py:697-703,796,805` |

## Serialization contract

| Rule | Detail | Code |
| --- | --- | --- |
| Empty list | `key: []` inline, never `key:` then `[]` on the next line | `yamlFormData.ts:382` |
| List entry layout | first key at column 4 (`fieldLine`), siblings at column 2 (`siblingFieldLine`); constants `LIST_KEY_INDENT = "  "`, `LIST_ITEM_INDENT = "    "` | `yamlFormData.ts:362-375` |
| Multi-line prose | `>-` (folded), never `|` (literal); every line indented 2 spaces including the first; input `.trim()`ed | `yamlFormData.ts:343-350` |
| Unsafe scalars | quote when the value matches `YAML_UNSAFE`; escape with JSON double quotes | `yamlFormData.ts:315,326-329` |
| Unicode and order | `safe_dump(allow_unicode=True, sort_keys=False, default_flow_style=False, width=120)` keeps Unicode and insertion order | `backend/yaml_helpers.py:142-153`; `README.md:75` |

## The four original bugs

From `odd/tasks/bug-repair-yaml-data-loss.md`:

1. **BUG 1 — root:** `serializeFormDataToYaml` emitted invalid YAML.
2. **BUG 1b:** `key:` followed by `[]` on a separate line — "YAML inválido: \"can not read an implicit mapping pair\"" (`:25`).
3. **BUG 1c:** `yamlString` used a heuristic regex (`:34`).
4. **BUG 1d:** `yamlMultiline` used `|` (literal) instead of `>-` (folded) (`:49`).

The bug doc `:7-23` carries the lesson: "El prefijo `- ` (2 columnas) + los 2 espacios de `fieldLine` = 4 columnas, mientras el hermano `items:` iba a 2. **PyYAML es leniente y lo aceptaba; js-yaml es estricto y lo rechaza**".

**BUG 2 — data loss (the severe one)** and **BUG 3 — no formatting** share the same root: the repair path rewrote the whole document with no guard.

## Dual parser strictness

| Parser | Where | Strictness | Consequence |
| --- | --- | --- | --- |
| js-yaml | `frontend/src/lib/yamlValidator.ts:22` | strict | rejects what the backend accepted |
| PyYAML | backend | lenient | accepts what the frontend rejects |

`odd/tasks/bug-repair-yaml-data-loss.md:123-136` holds the verification table: "El frontend valida con js-yaml (strict), el backend con PyYAML (lenient)". Any serializer change must round-trip through **both**.

## Repair pipeline and its guards

Order, `backend/application/services/yaml_editor_service.py:110,131,184,200`:

1. Local syntax check (`parse_yaml_safe`).
2. Local schema check (`validate_yaml_schema`).
3. If both pass, return the YAML untouched — **no LLM call** (`odd/tasks/yaml-repair.md:16-19`).
4. LLM call with the CRITICAL RULES prompt (`:88-102`): "Output ONLY a valid YAML document. No prose, no ``` fences" and "Preserve all present candidate facts verbatim".
5. Drift guard (`:195-196`): extract every number with `\d+(?:[.,]\d+)*` and every word of 3+ characters with `[^\W\d_]{3,}` from both texts and compare. The doc `:139-160` ("Fix 3 — El guard no veía las métricas") records that the first guard missed metrics, which is why numbers count at any length.
6. Normalize the result through `safe_dump` (`:409,486,537` return "Se devolvió tu texto original sin tocar" on drift).

Frontend side, `frontend/src/hooks/useYamlEditor.ts`:

- Backup snapshot before the LLM call: `:377` (manual repair), `:144` (auto repair).
- Degenerate guard `:37`: `const threshold = Math.max(3, Math.floor(originalLines * 0.4));`, applied at `:194` and `:420`.
- On `ok:false` the textarea is never touched (`:396`).

## SSE event shapes

| Event | Payload | Consumer |
| --- | --- | --- |
| `yaml_ready` | the YAML, on the edit-before-generate path | `generation_service.py:697-703` |
| `Finished` | `"yaml": yaml_payload` alongside the result | `generation_service.py:796,805` → `useGeneration.ts:485-486` → `ResultsPanel.tsx:134,143` |

The CTA bug (`odd/tasks/bug-edit-yaml-cta-not-visible.md:5-25`): the button is gated on `lastGeneratedYaml` being truthy, and a direct generation never set it — "CTA invisible tras una generación directa".

## Superseded docs and stale references

- `odd/tasks/edit-before-generate-yaml.md` is **historical**: `yaml-editor-restore.md:6-9` — "Re-implementación del feature `edit-before-generate-yaml` que estaba WIP y se perdió durante el reset de ToolApp.tsx / main.py en el commit c68c28b". Use it for intent only.
- `odd/tasks/yaml-repair.md` still points at `backend/main.py`; after the hexagonal split the helpers live in `backend/application/services/yaml_editor_service.py`. Its specs S1-S7 stay authoritative.
- `odd/tasks/yaml-editor-restore.md:6-9` lists T9/T11 as blocked; the tree now has `backend/tests/test_yaml_endpoints.py` and `test_yaml_endpoints_e2e.py`. Do not assume the end-to-end smoke with LLM keys is done.
- `odd/tasks/next-up-roadmap.md:5` — "Este doc **no** es un work-unit**.** Audit preview, DOCX export and cancel-generation are unimplemented plans.
- Stale line references to ignore: `bug-edit-yaml-cta-not-visible.md:31` "`main.py:1367`" and `:46` "`ToolApp.tsx:684`" — the code is now `generation_service.py:796,805` and `useGeneration.ts:485`.
- `odd/tasks/yaml-editor-ux-refactor.md` covers visual layout only; it explicitly leaves the backend and the hooks' logic alone.
- NOT FOUND: any process doc for the structured form editor (`frontend/src/lib/yamlFormData.ts`); its only written source is `bug-repair-yaml-data-loss.md`.
