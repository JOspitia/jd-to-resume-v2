---
name: yaml-artifact-pipeline
description: "Trigger: yaml editor, yaml serializer, repair yaml, bad indentation of a sequence entry, edit yaml before generating, re-edit yaml after generating, editar yaml. Change the YAML artifact pipeline without losing the user's text."
license: Apache-2.0
metadata:
  author: "JOspitia"
  version: "1.0"
---

## Activation Contract

Activate when changing the YAML pipeline: serializer, validator, AI repair, edit-before-generate, reopen, editor UI.

## Hard Rules

1. Inline `key: []`, never bare `key:`. — `frontend/src/lib/yamlFormData.ts:382`
2. Entry key column 4, siblings column 2. — `frontend/src/lib/yamlFormData.ts:362-375`
3. `>-` not `|`; indent 2, `.trim()`. — `frontend/src/lib/yamlFormData.ts:343-350`
4. Quote `YAML_UNSAFE` scalars. — `frontend/src/lib/yamlFormData.ts:315,326-329`
5. Validate with js-yaml and PyYAML. — `frontend/src/lib/yamlValidator.ts:22`
6. Snapshot before any LLM call; never overwrite the textarea. — `frontend/src/hooks/useYamlEditor.ts:144,377,396`
7. Reject a repair under `max(3, 40%)` of the original. — `frontend/src/hooks/useYamlEditor.ts:37,194,420`
8. Structure only, never content; drift → original + `ok:false`. — `backend/application/services/yaml_editor_service.py:195-196,409,486,537`
9. Validate locally; zero LLM calls when valid. — `backend/application/services/yaml_editor_service.py:110,131`
10. One LLM call per generation; audit prompt once. — `backend/routes/yaml_editor_router.py:67,198,253`
11. Emit YAML on `Finished` and `yaml_ready`; gate the CTA. — `backend/application/services/generation_service.py:796,805`
12. Re-serialize with `yaml.safe_dump`; bad YAML → HTTP 400. — `backend/yaml_helpers.py:142-153`

## Decision Gates

| Situation | Action |
| --- | --- |
| Empty field | `''` or `key: []` |
| js-yaml rejects it | Snapshot, repair, validate, set |
| Backend cannot parse | HTTP 400 + parser message |
| Repair changed meaning | `ok:false` + original text |
| Degenerate repair | Reject via the 40% / 3-line guard |
| CTA missing | `Finished` carries `yaml` |
| Audit, no PDF | POST `/api/analyze-yaml`; record `YAML v{n}` |
| Re-edit after generating | Copy the snapshot back; no LLM |
| Editor closed | Clear content, flags, error, backup, flag |

## Execution Steps

1. Read `odd/tasks/*.md` incl. `## Log`.
2. Find the owner: serializer, validator, editor, panel, card, SSE, backend.
3. Serialization change: touch only the serializer helpers.
4. Repair change: syntax → schema → LLM → drift → normalize.
5. UI repair change: backup → validate → guard → `setYamlContent`.
6. SSE change: keep `yaml_ready` and `yaml` on `Finished`.
7. No LLM call in `/api/render-from-yaml` or `/api/analyze-yaml`.
8. Verify: `python -m pytest -q backend/tests` + parser round-trip.
9. Append the quote and fix to the doc's `## Log`.

## Output Contract

Return:
- Files modified and their layer.
- Verification result and dual-parser check.
- Whether the user's text could be lost.
- Any stale doc location.

## References

- `references/yaml-contract.md` — contract, parsers, drift.
- `assets/yaml-templates.md` — skeleton, fixture, harness.
