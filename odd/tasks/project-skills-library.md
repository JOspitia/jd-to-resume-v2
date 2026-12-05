# Biblioteca de skills del proyecto

Feature: convertir los md de proceso de `odd/tasks/` y las convenciones reales del repo en skills LLM-first dentro de `.atl/skills/`, para que cualquier agente que lea el registro encuentre el contrato correcto antes de tocar código.

## Specs

- **S1** — "tambien si peudes crear skills para este proyecot": las skills viven en `.atl/skills/<nombre>/SKILL.md` de ESTE repo y quedan indexadas en `.atl/skill-registry.md`, para que un delegador las encuentre y las pase por path exacto.
- **S2** — "ejemplo programación en python buenas practicas arquitectura": al menos una skill codifica las buenas prácticas de Python y la arquitectura (ports & adapters) TAL COMO ESTÁN en el código hoy, no como el wishlist de los docs.
- **S3** — "tengo varios md de procesos que puedes crear skills": cada cluster de proceso documentado en `odd/tasks/` se convierte en una skill, y cada regla cita evidencia real (`path:line`) del doc o del código.

## Tasks

- **T1** (S1, S2) — `python-backend-architecture`: capas y qué puede importar qué, ports/adapters, dataclass vs TypedDict vs Pydantic, errores de dominio → HTTP, pytest, prints ASCII en Windows. Ruta: inline. Commit previsto: `feat(skills): add python backend architecture skill`.
- **T2** (S3) — `yaml-artifact-pipeline`: contrato de serialización YAML, doble parser (js-yaml estricto / PyYAML lenient), guardas de repair (drift + degenerado), contrato SSE `yaml_ready`/`Finished`, visibilidad del CTA. Ruta: inline. Commit previsto: `feat(skills): add yaml artifact pipeline skill`.
- **T3** (S3) — `domain-tailoring`: registro de dominios, ancla byte-equivalence del prompt tech, taxonomía y labels ES/EN por dominio, simetría `force_language`, los NO-hacer del roadmap. Ruta: inline. Commit previsto: `feat(skills): add domain tailoring skill`.
- **T4** (S3) — `job-search-feature`: capa feature de vacantes (endpoints y scopes, caché y stale, prescore determinista, saved searches, alertas) y su frontera explícita con la capa provider. Ruta: inline. Commit previsto: `feat(skills): add job search feature skill`.
- **T5** (S3) — `ats-output-integrity`: propagación de `domain_game`, URL completa en la capa de texto del PDF, verificación en print a 554pt, foto que fragmenta la URL, canary de render. Ruta: inline. Commit previsto: `feat(skills): add ats output integrity skill`.
- **T6** (S3) — `frontend-ux-conventions`: hooks con la lógica vs componentes presentacionales, `Section`/`ActionBar`/`ResultsPanel`, cero cambios de contrato HTTP en una tarea de UX. Ruta: inline. Commit previsto: `feat(skills): add frontend ux conventions skill`.
- **T7** (S1) — Refresh de `.atl/skill-registry.md` y verificación de frontmatter + orden de secciones de las 6 skills. Ruta: inline. Commit previsto: `chore(skills): refresh the skill registry`.

## Log

- **L1** (pedido original, verbatim): "tambien si peudes crear skills para este proyecot ejemplo programación en python buenas practicas arquitectura tengo varios md de procesos que puedes crear skills"
- **L2** (decisión del usuario): materializar los 6 clusters completos, no 2 ni 4 — elegido en la consulta de alcance, con el criterio "cobertura de los md de proceso contra carga de revisión".
- **L3** (contexto de la sesión anterior): el primer pedido ("Create or update an LLM-first skill for:") llegó con el tema vacío; el usuario eligió "Job-source provider integration", ya entregado en `.atl/skills/job-search-provider/`. Esta feature NO lo modifica: sólo define la frontera feature↔provider en `job-search-feature`.
- **L4** (evidencia): tres exploradores read-only mapearon los 15 md de `odd/tasks/` con citas `path:line` y detectaron desviaciones doc↔código (helpers migrados de `main.py` a `application/services/`, el canary que sólo corre en el path Playwright, `force_language` todavía sin simetría ES). Esas desviaciones quedan documentadas dentro de cada skill, no como un workaround silencioso.
- **L5** (entregado): las 6 skills de T1-T6 existen en `.atl/skills/` con `SKILL.md` + `references/` + `assets/`, y el registro `.atl/skill-registry.md` las indexa como scope `project`. Verificación: frontmatter YAML válido, `description` en una sola línea física y con prefijo `Trigger:`, las 6 secciones en el orden que exige el style guide, los archivos de `references/`/`assets/` referenciados existen, y ningún `Keywords` section.
- **L6** (proceso): el primer pase quedó entre 1102 y 1766 tokens estimados, por encima del máximo recomendado (700). El recorte se delegó a un worker, que colapsó 4 de 7 y fue cancelado a mitad; las 3 restantes se recortaron inline. Las 7 quedaron entre 697 y 700 tokens (chars/4), con todas las reglas y sus citas `path:line` intactas: el detalle que no entra en `SKILL.md` vive en `references/`.
- **L7** (commits): NO se ejecutó ningún commit. El árbol tiene trabajo sin commitear de otra sesión (providers, `job_search_service.py`, frontend de vacantes, docs nuevas) y un `.gitignore` pendiente ignora `.atl/` en bloque, así que las skills nuevas son untracked y requieren `git add -f .atl/skills/<nombre>` para entrar. La decisión de commitear es del humano.
- **L8** (entrega): el humano pidió "guardar todo en git, un solo PR, y actualizar main". La rama `feat/vacantes-cache-y-biblioteca-skills` lleva 6 commits y 6039 líneas insertadas contra `origin/main`: los 2 commits que ya estaban en `main` local sin pushear (`ab9c222`, `96991bf`), más 4 commits nuevos — `feat(jobs)` (caché persistente + búsqueda por CV), `feat(ui)` (keywords opcionales con CV), `docs(roadmaps)` (los 3 documentos de `docs/`) y `feat(skills)` (esta feature). Es un único PR por decisión explícita del humano, muy por encima del heurístico de ~400 líneas por slice; las unidades de trabajo siguen separadas en commits dentro de la rama.
- **L9** (fix de ignore): dos reglas preexistentes del `.gitignore` impedían versionar la biblioteca: `*.atl` (línea 11) se comía el directorio `.atl/` completo, y `assets/` (línea 3) se comía los `assets/` de cada skill. Se agregaron las excepciones `!/.atl/` y `!/.atl/skills/**/assets/`, y el cache del registro pasó a ser local (`.atl/.gitignore` lo ignora y se des-trackeó).
