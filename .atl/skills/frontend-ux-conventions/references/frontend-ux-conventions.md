# Frontend UX conventions reference

The house style that the `yaml-editor-ux-refactor` landed. It applies to the React app in `frontend/src`.

## Structure today

`frontend/src/`: `ToolApp.tsx` (the orchestrator: Sections at `:358,365,375,405,423`, `ActionBar` at `:584`, container `pb-44` at `:254`), `LandingPage.tsx`, `App.tsx`, `main.tsx`.

`frontend/src/components/`: `ActionBar.tsx`, `AdvancedOptions.tsx`, `AuditPanel.tsx`, `CoverLetterOptions.tsx`, `CoverLetterPanel.tsx`, `CvUploader.tsx`, `DeliverableSwitch.tsx`, `ErrorBoundary.tsx`, `GenerationProgress.tsx`, `JobContext.tsx`, `PdfPreviewModal.tsx`, `PhotoField.tsx`, `ProfileSelector.tsx`, `RedesignPanel.tsx`, `ResultsPanel.tsx`, `ScoreHistory.tsx`, `Section.tsx`, `ThemeToggle.tsx`, `VacantesTab.tsx`, `VacantesCard.tsx`, `VacantesDetail.tsx`, `VacantesForm.tsx`, `VacantesList.tsx`, `VacantesMatch.tsx`, `VacantesMessage.tsx`, `YamlEditorPanel.tsx`, `YamlFormEditor.tsx`, `ui/{Card,Button,Badge}.tsx`.

`frontend/src/hooks/`: `useAudit.ts`, `useCoverLetter.ts`, `useGeneration.ts`, `useJobSearch.ts`, `useProfile.ts`, `useRedesign.ts`, `useTheme.ts`, `useYamlEditor.ts`.

`frontend/src/lib/`: `api.ts`, `pdf.ts`, `jobsApi.ts`, `renderFromYaml.ts`, `designOptions.ts`, `session.ts`, `utils.ts`, `yamlFormData.ts`, `yamlValidator.ts`. `frontend/src/types/`: `jobs.ts`, `audit.ts`, `coverLetter.ts`, `js-yaml.d.ts`.

## Slot decision table

| Slot | Holds | Source |
| --- | --- | --- |
| `Section` | one step of the main flow, with a number, a title, and an optional action | `frontend/src/components/Section.tsx:60` |
| `AdvancedOptions` | secondary, collapsible settings | `frontend/src/components/AdvancedOptions.tsx:29` |
| `ActionBar` | exactly one action: Generate | `frontend/src/components/ActionBar.tsx:59-73` |
| `ResultsPanel` | the success card and its secondary actions | `frontend/src/components/ResultsPanel.tsx:188,198,215` |
| own component | anything else, wired from a hook | `frontend/src/components/` |

Always-visible options live outside the toggle: theme, accent and translate (`AdvancedOptions.tsx:100-220`).

## Storage keys

| Key | Owner |
| --- | --- |
| `jd-to-resume.advanced-options` | the collapsible group's state (`AdvancedOptions.tsx:29`); the first visit opens it (`:73`) |

## Accessibility checklist

- `aria-expanded` plus `aria-controls` on a collapsible trigger (`AdvancedOptions.tsx:222-223`).
- `aria-labelledby` on a section (`Section.tsx:88`).
- Every interactive control keeps its accessible name and its keyboard focus.

## What the doc says NOT to touch

`odd/tasks/yaml-editor-ux-refactor.md:73-79`:

> - `backend/` (ningún archivo).
> - Las llamadas HTTP (URLs, FormData fields, SSE branches).
> - Los hooks (useProfile, useGeneration, useYamlEditor, useAudit) — su lógica está bien.
> - La lib/ de shadcn/ui primitives.

## Doc-to-code divergences

Do not encode these doc statements as rules; the code is the truth.

| Doc says | Code today |
| --- | --- |
| 11 components and 4 hooks in the final tree | 27 components and 8 hooks |
| S2 "rm-tag" | `Section.tsx:80-98` uses the `<Card>` and `<Badge>` primitives ("PR5 polish: now uses the <Card> and <Badge> primitives") |
| S5 "flex-row gap-3" | a grid: `JobContext.tsx:157` `grid grid-cols-1 sm:grid-cols-3 gap-2` |
| S4 label "▼ Opciones Avanzadas" | "Más opciones" with "Ocultar"/"Mostrar" (`AdvancedOptions.tsx:224-231`) |
| S7 `sticky bottom-0` | `fixed bottom-0 inset-x-0 z-40` (`ActionBar.tsx:55`) |

## The photo flow is split

The candidate-photo feature has two halves, and they belong to two skills:

- **Frontend half** (this skill): the `PhotoField` preview, the clear button, the error state, the size guard `MAX_PHOTO_BYTES = 5 * 1024 * 1024` (`frontend/src/hooks/useProfile.ts:211`), and the accepted formats ("Usá una imagen PNG, JPG, GIF o WebP." `:219`).
- **Backend and render half** (`ats-output-integrity`): the photo reaches four renderers, it is the cause of the URL fragmentation, and `backend/photo_helpers.py:66-77` detects the format by magic bytes (`RIFF....WEBP` at `:73`).

## Superseded state

`odd/tasks/optional-candidate-photo.md` L5 ("`/api/clear-cache` no limpiaba fotos") is closed: `backend/routes/assets_router.py:61-80` prunes photos now.

## Verbatim requests

`odd/tasks/yaml-editor-ux-refactor.md:91`:

> "necesito mejorar el ux desing del front al agregar tantas cosas perdio lo intuitivo, podrías en base a skills de diseño de react implementar de la mejor forma reorganizando todos los componentes para mejorar el ux desing, claro sin modificar las api del back que consumen para evitar cualquier tipo de daño"

`odd/tasks/optional-candidate-photo.md:66`:

> "poner la opción de agregar foto indiferente del perfil que sea opcional"
