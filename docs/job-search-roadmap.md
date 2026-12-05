# Runbook de Implementación: Buscador de Vacantes, Caché Supabase/SQLite y Matching Semántico

> **Propósito**: Guía paso a paso ejecutable por una IA o desarrollador para escalar el módulo de `Vacantes` en `jd-to-resume`. Cada fase especifica **archivos exactos**, **contratos/código**, **invariantes que no se deben romper**, **camino feliz**, **caminos tristes**, **tests a escribir** y **comandos de verificación**.

---

## Contexto Actual e Invariantes (NO ROMPER)

Antes de editar cualquier archivo, respeta estas reglas ya vigentes en el repositorio:

1. **Arquitectura Hexagonal**:
   - `backend/domain/*` no importa `adapters`, `routes`, `fastapi`, ni librerías HTTP.
   - `backend/ports/*` define `Protocol` (`JobSearchProvider` en `backend/ports/job_search.py`).
   - `backend/application/services/*` orquesta casos de uso usando solo `domain` y `ports`.
   - `backend/main.py` es la raíz de composición que instancia adaptadores y los inyecta en los routers.
2. **Invariantes probadas en `pytest`** (ejecutar siempre desde `backend/`):
   - `test_the_real_providers_declare_their_detail_budget`: `ComputrabajoJobProvider.detail_fetch_budget == 12`, el resto `== 0`. **No cambiar** estos atributos de clase.
   - `test_the_default_per_provider_limit_is_25`: `DEFAULT_PER_PROVIDER_LIMIT == 25` en `backend/application/services/job_search_service.py`. (El override a `50` se pasa al instanciar el servicio o desde el request).
   - `test_the_weight_of_the_unanswered_requirements_is_not_redistributed` y `test_the_role_is_compared_across_languages` en `backend/tests/test_job_prescore.py`: `prescore_title(title, cv_text)` sin `query_keywords` debe mantener su comportamiento exacto actual.
   - `test_freshness_filter_keeps_postings_without_a_date`: `_apply_filters` debe seguir conservando ofertas con `posted_at is None`.
3. **Comando base de pruebas**:
   ```powershell
   Push-Location backend
   .\venv\Scripts\python.exe -m pytest tests\test_job_prescore.py tests\test_job_search_service.py tests\test_jobs_router.py tests\test_job_cache_and_cv_search.py tests\test_job_search_factory.py -q
   Pop-Location
   ```

---

## Fase 0: Persistencia Dual (SQLite o Supabase via Port / Adapter)

### Objetivo
Permitir que la caché de vacantes (`job_page_cache`, `job_detail_cache`) y búsquedas guardadas (`saved_searches`) funcionen tanto en **SQLite** (local/tests) como en **Supabase PostgreSQL** (producción en la nube), controlado por variables de entorno.

### Variables de Entorno
| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `JOBS_STORAGE_BACKEND` | `"sqlite"` | `"sqlite"` o `"supabase"` |
| `JOBS_DB_PATH` | `backend/output/jobs.sqlite3` | Ruta local si backend es `"sqlite"` |
| `SUPABASE_URL` | `""` | URL del proyecto Supabase (requerido si `"supabase"`) |
| `SUPABASE_SERVICE_ROLE_KEY` | `""` | Service role key (solo backend, nunca frontend) |

### Paso a paso de implementación

#### Paso 0.1 — Ejecutar SQL en Supabase (SQL Editor)
```sql
CREATE TABLE IF NOT EXISTS job_page_cache (
    cache_key TEXT PRIMARY KEY,
    stored_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    postings_json JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_page_cache_stored_at
    ON job_page_cache (stored_at);

CREATE TABLE IF NOT EXISTS job_detail_cache (
    job_id TEXT PRIMARY KEY,
    stored_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    posting_json JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS saved_searches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NULL,
    name TEXT NOT NULL,
    keywords TEXT NOT NULL,
    location TEXT NULL,
    freshness_seconds INTEGER NULL,
    language TEXT NOT NULL DEFAULT 'any',
    modality TEXT NOT NULL DEFAULT 'any',
    cv_id TEXT NULL,
    alerts_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_polled_at TIMESTAMPTZ NULL
);
```

#### Paso 0.2 — Crear puerto `backend/ports/job_cache.py`
Definir `JobCacheRepository(Protocol)` con la firma exacta que hoy implementa `JobCacheStore` (`backend/application/services/job_cache_store.py`):
```python
from __future__ import annotations
from typing import Protocol, Sequence, runtime_checkable
from domain.job_posting import JobPosting

PageCacheKey = tuple[str, str, str | None, int | None, int]

@runtime_checkable
class JobCacheRepository(Protocol):
    def get_page(
        self, key: PageCacheKey, max_age_seconds: float, *, now: float | None = None
    ) -> list[JobPosting] | None: ...

    def put_page(
        self, key: PageCacheKey, postings: Sequence[JobPosting], *, now: float | None = None
    ) -> None: ...

    def get_detail(
        self,
        job_id: str,
        max_age_seconds: float,
        *,
        now: float | None = None,
        allow_stale: bool = False,
    ) -> tuple[bool, JobPosting] | None: ...

    def put_detail(
        self, job_id: str, posting: JobPosting, *, now: float | None = None
    ) -> None: ...
```

#### Paso 0.3 — Crear adaptador `backend/adapters/persistence/supabase_job_cache.py`
1. Añadir `supabase>=2.0.0` (o `httpx` contra PostgREST) a `backend/requirements.txt`.
2. Reutilizar `_serialize_posting` y `_deserialize_posting` de `application/services/job_cache_store.py` (extraerlas a `backend/application/services/job_serialization.py` para no duplicar lógica).
3. Implementar `SupabaseJobCacheStore`:
   - Constructor: `__init__(self, url: str, service_role_key: str, *, client=None)` (`client` inyectable para tests offline con mock).
   - `_encode_page_key(key)` idéntico a `JobCacheStore._encode_page_key`.
   - En `get_page` / `get_detail`: consultar `.table("job_page_cache").select("stored_at, postings_json").eq("cache_key", encoded).maybe_single().execute()`. Parsear `stored_at` ISO8601 a `timestamp()`.
   - En `put_page` / `put_detail`: `upsert({...}, on_conflict="cache_key").execute()`.
   - Envolver toda llamada de red en `try/except Exception` logueando `logger.warning(...)` y retornando `None` en lectura (cache miss silencioso) o ignorando fallo de escritura para no tumbar la búsqueda.

#### Paso 0.4 — Actualizar `backend/application/services/job_search_service.py` y `backend/main.py`
1. En `JobSearchService.__init__`, tipar `cache_store: JobCacheRepository | None = None`.
2. En `JobSearchService.search` y `get_detail`, envolver lecturas/escrituras de `self._cache_store` en `try/except Exception` (si falla Supabase, sigue operando con `_page_cache` en RAM).
3. En `backend/main.py`: crear helper `_build_job_cache_store()`:
   - Si `os.getenv("JOBS_STORAGE_BACKEND", "sqlite").lower() == "supabase"` y existen `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY`, instanciar `SupabaseJobCacheStore(...)`.
   - De lo contrario (o si faltan credenciales, con `logger.warning`), usar `JobCacheStore(_JOBS_DB_PATH)`.

### Camino Feliz
1. `JOBS_STORAGE_BACKEND=supabase` configurado en producción.
2. Primera búsqueda consulta proveedores y hace `upsert` en `job_page_cache`.
3. Tras un redeploy o desde otra réplica, la misma búsqueda lee `job_page_cache` en <100 ms sin consultar portales externos.

### Caminos Tristes y Fallbacks
| Fallo | Comportamiento esperado |
| :--- | :--- |
| `JOBS_STORAGE_BACKEND=supabase` pero falta `SUPABASE_URL` | Log `WARNING` al arrancar y fallback automático a `JobCacheStore(_JOBS_DB_PATH)` |
| Supabase devuelve timeout / 5xx en `get_page` | Retorna `None` (cache miss); consulta proveedores normalmente |
| Supabase falla en `put_page` | Log `WARNING`; la página igual queda en `self._page_cache` (RAM) y responde `200 OK` |
| Tabla crece demasiado (>500 MB free tier) | Limpieza TTL: en `put_page`, 1% de las veces borrar filas con `stored_at < now - 24h` |

### Tests Obligatorios y Verificación
- Crear `backend/tests/test_supabase_job_cache.py` con cliente mock inyectable:
  1. `test_put_and_get_page_roundtrip`
  2. `test_expired_page_returns_none`
  3. `test_supabase_network_error_falls_back_gracefully_in_service`
- Ejecutar `pytest tests\test_supabase_job_cache.py tests\test_job_cache_and_cv_search.py -q`.

---

## Fase 1: Búsqueda Paralela de Proveedores

### Objetivo
Reducir la latencia de búsqueda inicial de `sum(tiempos)` (~30–45 s) a `max(tiempos)` (~8–15 s) manteniendo el orden determinista de fuentes y la seguridad en concurrencia.

### Paso a paso de implementación

#### Paso 1.1 — Hacer `JobCacheStore` seguro para múltiples hilos
En `backend/application/services/job_cache_store.py`:
- En `_connect(self)`: usar `sqlite3.connect(str(self._db_path), timeout=10.0, check_same_thread=False)`.
- En `_init_schema(self)`: activar `conn.execute("PRAGMA journal_mode=WAL;")` si `str(self._db_path) != ":memory:"`.

#### Paso 1.2 — Paralelizar `JobSearchService.search` en `backend/application/services/job_search_service.py`
1. Importar `threading` y `from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, as_completed`.
2. Añadir `self._lock = threading.Lock()` en `__init__`.
3. Proteger `self._budget_used`, `self._budget_spend`, `self._page_cache`, `self._detail_cache` y `self._merged` con `with self._lock:`.
4. Separar el bucle `for provider in self._providers:` en 2 fases dentro de `search()`:
   - **Paso A (Cache & Budget check síncrono bajo lock)**:
     - Si está en `_page_cache` o `self._cache_store` → agregar a `resolved_pages[idx]`.
     - Si agotó `max_searches_per_hour` → agregar a `failures_by_idx[idx]` y no lanzar hilo.
     - Si es *cache miss* → reservar budget (`self._budget_spend`) y agregar `(idx, provider, offset)` a `pending_fetches`.
   - **Paso B (Ejecución paralela de `pending_fetches`)**:
     ```python
     if pending_fetches:
         with ThreadPoolExecutor(max_workers=min(6, len(pending_fetches))) as executor:
             future_to_meta = {
                 executor.submit(provider.search, replace(query, start=offset)): (idx, provider, offset)
                 for idx, provider, offset in pending_fetches
             }
             try:
                 for future in as_completed(future_to_meta, timeout=25.0):
                     idx, provider, offset = future_to_meta[future]
                     try:
                         raw = list(future.result())
                     except (JobSearchThrottled, JobSearchError) as exc:
                         errors_by_idx[idx] = exc
                         continue
                     resolved_raw[idx] = (provider, offset, raw)
             except FuturesTimeoutError:
                 for future, (idx, provider, _) in future_to_meta.items():
                     if not future.done() and idx not in resolved_raw and idx not in errors_by_idx:
                         errors_by_idx[idx] = JobSearchError(f"{provider.provider_name}: timeout after 25s")
     ```
   - **Paso C (Reconstrucción determinista en el orden de `self._providers`)**:
     Iterar `for idx, provider in enumerate(self._providers):` para poblar `pages`, `failures`, `next_offsets`, `_page_cache` y `_cache_store`. Así el *round-robin* nunca cambia aunque Computrabajo termine antes que LinkedIn.

### Camino Feliz
- 5 proveedores sin caché se ejecutan en paralelo; el más lento tarda 7 s; respuesta lista en ~7 s con el orden exacto `linkedin_guest -> computrabajo -> magneto -> getonboard -> buscotrabajo`.

### Caminos Tristes y Fallbacks
| Fallo | Comportamiento esperado |
| :--- | :--- |
| 1 proveedor se cuelga (>25 s) | `as_completed` lanza `FuturesTimeoutError`; los otros 4 proveedores ya resueltos se devuelven completos y el lento aparece en `failures` |
| Todos los proveedores hacen timeout / error | Si existe `entry` en `_merged`, devuelve caché stale; si no, lanza `last_error` (`503` en router) |
| Exceso de hilos simultáneos | `max_workers` acotado a `min(6, len(pending_fetches))`; no usar `executor.shutdown(wait=True)` si un hilo quedó colgado — preferir crear el executor sin bloquear indefinidamente o respetar `DEFAULT_BUDGET_SECONDS` de cada adaptador (20 s) |

### Tests Obligatorios y Verificación
En `backend/tests/test_job_search_service.py`:
1. `test_parallel_providers_run_concurrently`: 3 proveedores con `time.sleep(0.2)` terminan en `< 0.45 s` (no `>= 0.6 s`).
2. `test_parallel_execution_preserves_provider_chain_order`: proveedor 2 termina más rápido que proveedor 1, pero el `round-robin` respeta `[p1, p2]`.
3. `test_timeout_in_one_provider_returns_others_and_reports_failure`.

---

## Fase 2: Expansión de Consultas (*Query Expansion*) basada en CV

### Objetivo
Cuando el usuario busca **solo con el CV** (sin escribir `keywords`), lanzar 2–3 consultas cortas complementarias (ES + EN + stack) en lugar de una sola cadena larga que los buscadores literales (Computrabajo, Magneto) no encuentran.

### Paso a paso de implementación

#### Paso 2.1 — Agregar `extract_search_queries_from_cv` en `backend/domain/job_prescore.py`
```python
_FAMILY_EN_LABEL: dict[str, str] = {
    "dev": "software developer",
    "analyst": "data analyst",
    "data": "data scientist",
    "design": "ux ui designer",
    "qa": "qa engineer",
    "devops": "devops engineer",
    "management": "tech lead",
}

def extract_search_queries_from_cv(cv_text: str, *, max_queries: int = 3) -> list[str]:
    """Return 1..max_queries short complementary queries derived from ``cv_text``."""
    primary = extract_search_keywords_from_cv(cv_text)
    if not primary:
        return []
    queries: list[str] = [primary]

    header = "\n".join(line.strip() for line in cv_text.splitlines()[:20] if line.strip())
    markers = _role_markers(header) or _role_markers(cv_text)
    families = [val for kind, val in markers if kind == "role"]
    skills = _skills(cv_text)

    if families:
        chosen = "dev" if "dev" in families else families[0]
        en_role = _FAMILY_EN_LABEL.get(chosen)
        if en_role and en_role.lower() != primary.lower():
            queries.append(en_role)

    if len(skills) >= 2:
        stack_query = f"{skills[0]} {skills[1]}"
        if stack_query.lower() not in {q.lower() for q in queries}:
            queries.append(stack_query)

    return queries[:max_queries]
```

#### Paso 2.2 — Orquestar sub-consultas en `backend/routes/jobs_router.py`
1. En `POST /api/jobs/search`:
   - Si `payload.keywords` viene vacío y `cv_text` existe:
     - Obtener `queries = extract_search_queries_from_cv(cv_text, max_queries=2)` (2 por defecto para no saturar `linkedin_guest` con demasiadas peticiones).
     - Ejecutar `service.search(q, ...)` para cada `q` (aprovechando caché), fusionar `postings` deduplicados y reordenar según `payload.sort`.
   - Alternativa más limpia en `JobSearchService`: agregar `search_multi(queries: Sequence[str], ...)` para que la fusión, deduplicación, ordenamiento y `visible_limit` (`page_size`) ocurran **dentro** del servicio con una sola firma limpia.
2. En `backend/schemas/job_models.py`: agregar campo opcional `resolved_keywords: Optional[str] = None` a `JobSearchMeta` para que el frontend pueda mostrar qué términos se buscaron automáticamente.

### Camino Feliz
- Usuario sube PDF de desarrollador Python/React, deja `Cargo o rol` vacío y pulsa Buscar.
- Se buscan `"desarrollador software python react"` y `"software developer"`, trayendo ofertas en español de Computrabajo/Magneto y en inglés de GetOnBoard/LinkedIn, deduplicadas y ordenadas.

### Caminos Tristes y Fallbacks
- `extract_search_queries_from_cv(cv_text)` devuelve `[]` (CV sin texto útil o ilegible) → responder `422` con mensaje claro para escribir el cargo manualmente.
- La 2da sub-consulta falla por throttling en LinkedIn → conservar resultados de la 1ra sub-consulta y reportar fallo parcial en `meta.failures`.

### Tests Obligatorios y Verificación
- `test_extract_search_queries_from_cv_generates_es_and_en_variants` en `test_job_prescore.py`.
- `test_cv_only_search_merges_expanded_queries_without_duplicates` en `test_job_cache_and_cv_search.py`.

---

## Fase 3: Deduplicación Difusa (*Fuzzy*) Cross-Plataforma

### Objetivo
Eliminar ofertas duplicadas entre distintos portales cuando el título varía ligeramente (`"Backend Dev (Remoto)"` vs `"Backend Dev"`) o la razón social incluye sufijos (`"Acme S.A.S."` vs `"Acme"`).

### Paso a paso de implementación

#### Paso 3.1 — Crear `backend/domain/job_dedup.py`
1. Definir constantes:
   - `_COMPANY_SUFFIX_RE = re.compile(r"\b(s\.?a\.?s\.?|s\.?a\.?|ltda\.?|s\.?r\.?l\.?|llc|inc\.?|corp\.?|gmbh|co\.?)\b", re.I)`
   - `_TITLE_NOISE_RE = re.compile(r"[\(\[]\s*(remoto|remote|h[ií]brido|hybrid|presencial|colombia|bogot[aá]|medell[ií]n|cali)[^\)\]]*[\)\]]", re.I)`
   - `_GENERIC_COMPANIES = frozenset({"", "confidencial", "empresa confidencial", "importante empresa", "confidential", "anonimo"})`
   - `_SENIORITY_RE = re.compile(r"\b(junior|jr|semi\s?senior|ssr|senior|sr|lead|intern|practicante|trainee)\b", re.I)`
2. Implementar funciones puras:
   - `normalize_company(company: str) -> str`
   - `normalize_title(title: str) -> str`
   - `is_fuzzy_duplicate(a: JobPosting, b: JobPosting, *, threshold: float = 0.88) -> bool`:
     - Si `normalize_company(a.company)` o `normalize_company(b.company)` está en `_GENERIC_COMPANIES` → `False`.
     - Si `normalize_company(a.company) != normalize_company(b.company)` → `False`.
     - Si ambos tienen seniority explícito y distinto (`junior` vs `senior`) → `False`.
     - Retornar `difflib.SequenceMatcher(None, normalize_title(a.title), normalize_title(b.title)).ratio() >= threshold`.
   - `pick_richer_posting(existing: JobPosting, candidate: JobPosting) -> JobPosting`:
     - Preferir el que tenga `(bool(description), bool(posted_at))` mayor; en empate gana `existing`.

#### Paso 3.2 — Integrar en `backend/application/services/job_search_service.py`
- Mantener un diccionario `by_company: dict[str, list[int]]` durante la fusión de páginas en `search()`.
- Al llegar cada `(name, posting)`:
  - Primero verificar `_dedup_key(posting)` exacto (URL o título+empresa exactos).
  - Luego comprobar `by_company.get(norm_company, [])` con `is_fuzzy_duplicate`: si coincide, reemplazar `pairs[idx]` con `pick_richer_posting(pairs[idx][1], posting)` si el entrante es más rico, y saltar inserción.

### Caminos Tristes y Fallbacks
- **Dos vacantes distintas en `"Empresa Confidencial"`**: bloqueado por `_GENERIC_COMPANIES` (no se deduplican).
- **`"Java Junior"` vs `"Java Senior"` en la misma empresa**: bloqueado por validación de seniority.

### Tests Obligatorios
Crear `backend/tests/test_job_dedup.py`:
1. `test_merges_same_role_with_sas_suffix_and_remote_tag_and_keeps_richer_description`
2. `test_does_not_merge_confidential_companies`
3. `test_does_not_merge_different_seniorities`

---

## Fase 4: Matching Semántico Local (TF-IDF / Embeddings)

### Objetivo
Detectar afinidad semántica más allá de `_SKILL_PHRASES` sin llamadas a LLMs externos.

### Paso a paso de implementación

#### Paso 4.1 — Crear `backend/domain/job_semantic.py` (Nivel ligero sin modelos pesados)
Implementar TF-IDF + coseno puro en Python (`math.log`, `collections.Counter`, bigramas `(1, 2)` + stopwords ES/EN) **o** usando `scikit-learn` (`TfidfVectorizer`, `cosine_similarity`):
```python
def batch_semantic_similarity(cv_text: str, posting_texts: Sequence[str]) -> list[float]:
    """Return cosine similarity in [0.0, 1.0] for each posting against cv_text."""
    ...
```
- **Regla de texto mínimo**: si `len(posting_text.strip()) < 40`, devolver `0.0` (evita ruido estadístico en títulos muy cortos).
- **Calibración**: en TF-IDF coseno sobre CV vs JD, `0.35–0.45` ya es muy alto; escalar `min(1.0, raw_cosine / 0.40)`.

#### Paso 4.2 — Integrar en `backend/domain/job_prescore.py`
1. Agregar parámetro opcional `semantic_score: float | None = None` a `prescore_title(...)` (default `None` para preservar 100% los tests existentes).
2. En `JobSearchService._result(...)`:
   - Calcular `semantic_scores = batch_semantic_similarity(cv_text, [f"{p.title}\n{p.description or ''}" for p in postings])`.
   - Pasar `semantic_score=semantic_scores[i]` a `prescore_title(...)`.
   - Cuando `semantic_score is not None` y `(posting.description or "").strip()`: incluir componente `"semantic_match"` (peso `0.25`, ajustando `requirements_match` a `0.50`, `title_match` a `0.15`, `criteria_match` a `0.10`).

#### Paso 4.3 — Opcional (Nivel Avanzado: `fastembed`)
Si el servidor cuenta con ≥2 GB RAM, envolver en `try: from fastembed import TextEmbedding` con modelo `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (lazy singleton). Si falla el import o hay `MemoryError`, caer automáticamente al calculador TF-IDF de Paso 4.1.

### Tests Obligatorios
1. `test_prescore_title_without_semantic_score_keeps_legacy_weights`
2. `test_semantic_similarity_boosts_synonymous_jd_above_unrelated_jd`
3. `test_short_text_returns_zero_semantic_similarity`

---

## Fase 5: Enriquecimiento Progresivo en Segundo Plano

### Objetivo
Descargar progresivamente las descripciones faltantes (Computrabajo y Magneto) en segundo plano después de responder al usuario, guardándolas en `JobCacheStore` (`job_detail_cache`) para que "Cargar más" o búsquedas posteriores ya tengan match real.

### Paso a paso de implementación
1. Crear `backend/application/services/detail_enrichment_worker.py`:
   - Cola acotada `queue.Queue(maxsize=100)` + `in_flight: set[str]` + `paused_until: dict[str, float]` (circuit breaker).
   - Método `enqueue(provider_name: str, job_id: str)`: ignora si `provider_name == "linkedin_guest"`, si ya está en `in_flight`, o si el proveedor está pausado.
   - Hilo daemon (`_run_loop`) con `start()` y `stop()`:
     - Respeta intervalo mínimo por proveedor (`1.5 s` Computrabajo, `2.0 s` Magneto).
     - Verifica primero `cache_store.get_detail(job_id, ttl)`.
     - Llama `provider.get_detail(job_id)`:
       - Si responde con descripción → `cache_store.put_detail(job_id, detail)`.
       - Si lanza `JobSearchThrottled` → `paused_until[provider_name] = time.monotonic() + 900.0` (pausa 15 min).
2. En `backend/main.py`: arrancar el worker en el `lifespan` de FastAPI y detenerlo en `shutdown`.
3. En `JobSearchService._result(...)`: si hay `enrichment_worker` inyectado, encolar hasta 20 `job_id` visibles sin descripción de `computrabajo` y `magneto`.

### Caminos Tristes y Fallbacks
- Cola llena (`queue.Full`): descartar silenciosamente nuevos ítems sin bloquear nunca el request HTTP.
- `429` o `999` en Magneto: circuit breaker pausa a Magneto por 15 minutos sin afectar a Computrabajo.

---

## Fase 6: Nuevos Proveedores Gratuitos Estructurados (RemoteOK / Remotive)

### Paso a paso de implementación
1. Crear `backend/adapters/jobs/remoteok_provider.py`:
   - `provider_name = "remoteok"`, `cache_ttl_seconds = 1800`, `detail_fetch_budget = 0` (el listado ya trae descripción).
   - `GET https://remoteok.com/api` con `User-Agent` propio. Saltar elemento `0` (aviso legal), normalizar `position`, `company`, `location`, `url`, `date` (ISO8601), `description` (limpiar HTML con `html.unescape` + regex strip tags), `tags` en `criteria`.
   - Filtrar localmente por tokens de `query.keywords` y `query.location`.
2. Crear `backend/adapters/jobs/remotive_provider.py`:
   - `provider_name = "remotive"`, `cache_ttl_seconds = 1800`, `detail_fetch_budget = 0`.
   - `GET https://remotive.com/api/remote-jobs?search={urllib.parse.quote(query.keywords)}&limit=50`.
3. Registrar ambos en `backend/adapters/jobs/factory.py` (`REMOTEOK`, `REMOTIVE`) y agregarlos a `DEFAULT_PROVIDERS`.
4. Crear fixtures JSON locales (`backend/tests/remoteok_jobs.json`, `remotive_jobs.json`) y tests `test_remoteok_provider.py`, `test_remotive_provider.py`.
5. Actualizar `backend/tests/test_job_search_factory.py` para contemplar los nuevos nombres en `DEFAULT_PROVIDERS`.

---

## Fase 7: Seguimiento de Vacantes ("Guardada / Aplicada / Oculta")

### Paso a paso de implementación
1. **Backend**:
   - Crear `backend/application/services/job_state_store.py` (SQLite/Supabase) con tabla `job_user_states(user_id TEXT, job_id TEXT, status TEXT, posting_json TEXT, updated_at REAL, PRIMARY KEY (user_id, job_id))`.
   - En `backend/schemas/job_models.py`: agregar `JobStateType = Literal["saved", "applied", "hidden"]`, `JobStateRequest(status: JobStateType)`, y campo opcional `user_state: Optional[JobStateType] = None` en `JobPostingOut` + `include_hidden: bool = False` en `JobSearchRequest`.
   - En `backend/routes/jobs_router.py`:
     - `PUT /api/jobs/{job_id}/state`
     - `DELETE /api/jobs/{job_id}/state`
     - `GET /api/jobs/states` (declarar **antes** de `@router.get("/jobs/{job_id}")` igual que `/jobs/saved-searches`).
     - En `POST /api/jobs/search`: filtrar `hidden` si `not payload.include_hidden` y poblar `user_state` en cada tarjeta.
2. **Frontend**:
   - `frontend/src/types/jobs.ts`: añadir `user_state?: 'saved' | 'applied' | 'hidden' | null`.
   - `frontend/src/lib/jobsApi.ts`: funciones `setJobState(jobId, status)`, `deleteJobState(jobId)`, `listJobStates()`.
   - `frontend/src/components/VacantesCard.tsx`: botones de acción rápida (*Guardar*, *Aplicada*, *Ocultar*) con actualización optimista en `useJobSearch.ts`.

---

## Checklist Final de Verificación (Todo el Runbook)
```powershell
# 1. Backend tests completos
Push-Location backend
.\venv\Scripts\python.exe -m pytest -q
Pop-Location

# 2. Frontend lint + typecheck + build
Push-Location frontend
npm run lint
npm run build
Pop-Location
```
