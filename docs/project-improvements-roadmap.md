# Runbook de Implementación: Mejoras y Optimizaciones Generales del Proyecto

> **Propósito**: Guía paso a paso ejecutable por una IA o desarrollador para mejorar seguridad, rendimiento, observabilidad, calidad y despliegue de todo `jd-to-resume` (complementa a [job-search-roadmap.md](file:///c:/Users/Johan/.gemini/antigravity/scratch/CV/jd-to-resume/docs/job-search-roadmap.md)).

---

## Contexto Actual e Invariantes (NO ROMPER)

1. **Re-exports históricos en `backend/main.py`**:
   - Tests existentes (`test_security_fixes.py`, `test_persist_uploaded_photo.py`, `test_hexagonal_wiring.py`) importan directamente desde `main`:
     - `_RL_HITS`, `enforce_rate_limit`
     - `_JOBS_DB_PATH`, `_OUTPUT_DIR`, `_PHOTOS_DIR`
     - `_persist_uploaded_photo`
     - `call_llm_api`, `extract_linkedin_profile_data`, `extract_text`
   - **Regla**: cualquier refactor de `main.py` (como pasar a `lifespan`) debe **conservar** estos aliases/wrappers o actualizar simultáneamente los tests tras verificar con `pytest`.
2. **Prohibición de `SlowAPIASGIMiddleware` en SSE**:
   - `/api/generate`, `/api/analyze-ats` y `/api/render-from-yaml` transmiten SSE (*Server-Sent Events*). Usar `SlowAPIASGIMiddleware` corrompe los streams (`net::ERR_FAILED`). Mantener la llamada explícita `await enforce_rate_limit(request, scope=...)`.
3. **Comandos de verificación**:
   ```powershell
   Push-Location backend; .\venv\Scripts\python.exe -m pytest -q; Pop-Location
   Push-Location frontend; npm run lint; npm run build; Pop-Location
   ```

---

## Fase A: Seguridad CORS (`DELETE`/`PUT`), Validación de Archivos y Limpieza EXIF

### Objetivo
Corregir el bug latente de CORS que bloquea `DELETE` en producción y endurecer las subidas de PDFs/imágenes contra archivos maliciosos o gigantes.

### Archivos a modificar / crear
- Modificar: `backend/main.py`
- Crear: `backend/application/file_validation.py`
- Modificar: `backend/photo_helpers.py`
- Modificar: `backend/routes/jobs_router.py`, `backend/routes/generate_router.py`, `backend/routes/audit_router.py`, `backend/routes/cover_letter_router.py`
- Crear test: `backend/tests/test_file_validation.py`

### Paso a paso

#### Paso A.1 — Corregir `CORSMiddleware` en `backend/main.py`
En `backend/main.py` (alrededor de línea 74), cambiar:
```python
allow_methods=["GET", "POST", "OPTIONS"],
```
por:
```python
allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
```

#### Paso A.2 — Crear `backend/application/file_validation.py`
```python
from __future__ import annotations
from fastapi import HTTPException, UploadFile

MAX_PDF_BYTES = 10 * 1024 * 1024   # 10 MB
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB

async def read_validated_pdf(upload: UploadFile, *, max_bytes: int = MAX_PDF_BYTES) -> bytes:
    """Read an uploaded PDF enforcing size ceiling and %PDF- magic header."""
    content = await upload.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail=f"PDF exceeds maximum size of {max_bytes // (1024 * 1024)} MB.")
    if not content.lstrip()[:5].startswith(b"%PDF-"):
        raise HTTPException(status_code=422, detail="Invalid PDF file: missing %PDF- signature.")
    return content

def validate_image_bytes(content: bytes, *, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    """Validate JPEG/PNG/WebP magic bytes and size limit."""
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Image exceeds maximum size of {max_bytes // (1024 * 1024)} MB.")
    is_jpeg = content.startswith(b"\xff\xd8\xff")
    is_png = content.startswith(b"\x89PNG\r\n\x1a\n")
    is_webp = content.startswith(b"RIFF") and content[8:12] == b"WEBP"
    if not (is_jpeg or is_png or is_webp):
        raise HTTPException(status_code=422, detail="Unsupported image format; upload JPEG, PNG or WebP.")
    return content
```

#### Paso A.3 — Limpiar EXIF de fotos en `backend/photo_helpers.py`
1. Añadir `Pillow>=10.0.0` a `backend/requirements.txt` si no está presente.
2. En `persist_uploaded_photo`:
   - Llamar `validate_image_bytes(raw_bytes)`.
   - Abrir con `PIL.Image.open(BytesIO(raw_bytes))`, aplicar `ImageOps.exif_transpose(img)`, convertir a `"RGB"` si es necesario, y re-guardar en memoria sin metadata EXIF (`img.save(buf, format="JPEG", quality=90)`).
   - Fallback: si falla Pillow por un formato raro, propagar `HTTPException(422)`.

#### Paso A.4 — Conectar `read_validated_pdf` en los routers de subida
- `backend/routes/jobs_router.py` (`POST /api/jobs/cv`)
- `backend/routes/generate_router.py` (`POST /api/generate`)
- `backend/routes/audit_router.py` (`POST /api/analyze-ats`)
- `backend/routes/cover_letter_router.py` (`POST /api/cover-letter`)
Reemplazar `await file.read()` por `await read_validated_pdf(file)`.

### Camino Feliz y Caminos Tristes
- **Feliz**: PDF válido `<10 MB` o JPEG con rotación EXIF de celular → validado, orientación corregida, metadatos GPS eliminados.
- **Triste 1**: `.exe` renombrado a `cv.pdf` → `422 Invalid PDF file: missing %PDF- signature` antes de llamar a PyMuPDF.
- **Triste 2**: Archivo de 50 MB → `read(max_bytes + 1)` corta la lectura en 10 MB y devuelve `413` sin agotar la RAM.

### Verificación
- Crear `backend/tests/test_file_validation.py` probando PDF válido, `.exe` renombrado (`422`), PDF `>10 MB` (`413`), imagen falsa (`422`) y `OPTIONS`/`DELETE` en CORS.
- Ejecutar `pytest tests\test_file_validation.py tests\test_security_fixes.py tests\test_persist_uploaded_photo.py -q`.

---

## Fase B: Rendimiento Frontend (*Code Splitting* y *ErrorBoundary* por Chunk)

### Objetivo
Reducir el bundle JS inicial de `~570 kB` a `<260 kB` eliminando la advertencia de Vite y acelerando el primer renderizado.

### Archivos a modificar
- `frontend/src/ToolApp.tsx`
- `frontend/src/components/ErrorBoundary.tsx`
- `frontend/vite.config.ts`

### Paso a paso
1. En `frontend/src/ToolApp.tsx`:
   Reemplazar imports estáticos de paneles que no son visibles en la carga inicial por `React.lazy`:
   - `VacantesTab`
   - `YamlEditorPanel`
   - `AuditPanel`
   - `CoverLetterPanel`
   - `RedesignPanel`
   - `PdfPreviewModal`
   Ejemplo (usando named exports):
   ```tsx
   import { lazy, Suspense } from 'react';

   const VacantesTab = lazy(() =>
     import('./components/VacantesTab').then((m) => ({ default: m.VacantesTab })),
   );
   ```
2. Envolver el renderizado condicional de cada componente lazy con:
   ```tsx
   <ErrorBoundary>
     <Suspense fallback={<div className="p-6 font-mono text-xs text-muted-foreground">Cargando módulo...</div>}>
       <VacantesTab ... />
     </Suspense>
   </ErrorBoundary>
   ```
3. En `frontend/src/components/ErrorBoundary.tsx`, asegurar que si el error es un fallo de descarga de chunk (`ChunkLoadError` / `Failed to fetch dynamically imported module`), muestre un botón `<Button onClick={() => window.location.reload()}>Recargar página</Button>`.
4. En `frontend/vite.config.ts`, añadir `build.rollupOptions.output.manualChunks`:
   ```ts
   build: {
     rollupOptions: {
       output: {
         manualChunks: {
           react: ['react', 'react-dom'],
           motion: ['framer-motion'],
           icons: ['lucide-react'],
         },
       },
     },
   },
   ```

### Verificación
```powershell
Push-Location frontend
npm run lint
npm run build
Pop-Location
```
- **Criterio de éxito**: `vite build` termina sin advertencia `Some chunks are larger than 500 kB` y genera chunks separados para `VacantesTab`, `YamlEditorPanel`, etc.

---

## Fase C: Orquestador LLM (`Circuit Breaker`, Caché Determinista y Telemetría)

### Objetivo
Evitar esperar timeouts repetidos cuando un proveedor LLM está caído y evitar gastar tokens dos veces ante entradas idénticas (`audit`, `job_match`, `translation`).

### Archivos a modificar / crear
- Modificar: `backend/application/services/llm_orchestrator.py`
- Crear: `backend/application/services/llm_cache.py`
- Modificar: `backend/tests/test_llm_orchestrator.py`

### Paso a paso

#### Paso C.1 — Añadir *Circuit Breaker* en `backend/application/services/llm_orchestrator.py`
1. Añadir parámetros opcionales con defaults retrocompatibles en `LLMOrchestrator.__init__`:
   - `failure_threshold: int = 3`
   - `cooldown_seconds: float = 120.0`
   - `clock: Callable[[], float] = time.monotonic`
   - `cache: LLMCache | None = None`
2. Mantener estado por proveedor (`self._failures: dict[str, int]`, `self._open_until: dict[str, float]`):
   - Antes de intentar `provider`: si `self._clock() < self._open_until.get(provider.name, 0.0)`, saltarlo directamente (no esperar 50 s de timeout).
   - **Fallback si TODOS tienen circuito abierto**: ignorar `_open_until` en esa llamada y probar la lista completa en orden (evita falsos negativos si el servicio ya volvió).
   - Si `provider.complete(...)` tiene éxito: resetear `self._failures[provider.name] = 0` y limpiar `_open_until`.
   - Si falla: incrementar `_failures[provider.name]`; al alcanzar `failure_threshold`, setear `_open_until[provider.name] = self._clock() + self._cooldown_seconds`.

#### Paso C.2 — Añadir parámetro `cache_key_prefix: str | None = None` en `LLMOrchestrator.complete`
1. Firmar: `async def complete(self, prompt: str, *, model: str | None = None, use_cache: bool = False) -> str:` (`use_cache=False` por defecto para no romper llamadas que generan variantes creativas).
2. Activar `use_cache=True` en:
   - `backend/application/services/job_match_service.py` (deep match de una misma vacante + mismo CV).
   - `backend/application/services/audit_service.py` (auditoría idéntica CV + JD).
   - `backend/application/services/translation_service.py`.
3. La clave de caché es `sha256(f"{model or 'default'}\n{prompt}".encode()).hexdigest()`.
4. **Regla estricta**: solo guardar en caché si la respuesta no está vacía y (cuando aplique JSON) después de pasar la validación de esquema en el servicio llamador, o guardar solo respuestas válidas.

#### Paso C.3 — Telemetría estructurada
Loguear en `logger.info` para cada llamada:
`{"event": "llm_complete", "provider": provider.name, "latency_ms": ..., "cached": bool, "prompt_chars": len(prompt)}`.

### Verificación
En `backend/tests/test_llm_orchestrator.py`:
1. `test_circuit_breaker_skips_failing_provider_after_threshold`
2. `test_circuit_breaker_resets_after_cooldown_or_when_all_open`
3. `test_cache_returns_previous_response_without_calling_provider`

---

## Fase D: Limpieza Automática de Archivos (TTL) y Pool de Chromium

### Objetivo
Evitar llenado de disco en `backend/output/`, `backend/rendercv_output/` y `photos/`, y acelerar la generación de PDFs HTML con Playwright.

### Paso a paso

#### Paso D.1 — Crear `backend/application/services/cleanup_service.py`
```python
from __future__ import annotations
import logging
import os
import time
from pathlib import Path
from typing import Sequence

logger = logging.getLogger(__name__)

def cleanup_expired_files(
    directories: Sequence[Path],
    *,
    max_age_seconds: float = 86400.0,
    now: float | None = None,
    allowed_extensions: frozenset[str] = frozenset({".pdf", ".typ", ".jpg", ".jpeg", ".png", ".webp"}),
) -> int:
    """Delete temporary generated artifacts older than max_age_seconds."""
    current = time.time() if now is None else now
    removed = 0
    for directory in directories:
        if not directory.exists():
            continue
        for entry in directory.iterdir():
            if not entry.is_file():
                continue
            if entry.suffix.lower() not in allowed_extensions:
                continue
            try:
                age = current - entry.stat().st_mtime
                if age >= max_age_seconds:
                    entry.unlink(missing_ok=True)
                    removed += 1
            except OSError as exc:
                logger.warning("Failed to remove expired file %s: %s", entry, exc)
    return removed
```
- **Precaución**: excluir explícitamente `jobs.sqlite3` (por eso filtramos `allowed_extensions` — nunca borrar `.sqlite3` o `.db`!).
- Ejecutar `cleanup_expired_files([OUTPUT_DIR, PHOTOS_DIR])` al iniciar la app y cada 6 horas en un `asyncio.Task` dentro del `lifespan` de `backend/main.py` (configurable con `FILE_TTL_HOURS=24`).

#### Paso D.2 — Pool de navegador en `backend/adapters/pdf/playwright_html_adapter.py` y `backend/adapters/renderer/cover_letter_adapter.py`
1. Mantener un singleton/contexto reutilizable de `playwright` + `browser` protegido con `threading.Lock` (o `asyncio.Lock` según el método síncrono/asíncrono del adaptador).
2. En cada `render(...)`: crear un `browser.new_page()`, generar PDF, y cerrar **solo la página** en `finally`.
3. **Camino triste (`TargetClosedError` / crash de Chromium)**: si falla por navegador cerrado, cerrar/limpiar la referencia, relanzar Chromium **1 vez** y reintentar el render; si vuelve a fallar, propagar la excepción.
4. Añadir método `close()` en el adaptador y llamarlo en el `shutdown` del `lifespan` de `backend/main.py`.

---

## Fase E: `lifespan` en `main.py`, Rate Limiter Distribuido y `/api/health`

### Paso a paso

#### Paso E.1 — Endpoint `GET /api/health` en `backend/main.py`
```python
@app.get("/api/health")
def health_check():
    checks: dict[str, str] = {}
    healthy = True

    # 1. Storage writable
    try:
        _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        checks["storage"] = "ok"
    except OSError as exc:
        checks["storage"] = f"error: {exc}"
        healthy = False

    # 2. LLM providers configured
    checks["llm"] = "ok" if _llm_orchestrator.providers else "missing"

    # 3. SQLite / Cache DB
    try:
        _job_cache_store._connect().close()
        checks["jobs_db"] = "ok"
    except Exception as exc:
        checks["jobs_db"] = f"error: {exc}"
        healthy = False

    status_code = 200 if healthy else 503
    return JSONResponse(
        status_code=status_code,
        content={"status": "ok" if healthy else "degraded", "checks": checks},
    )
```

#### Paso E.2 — Rate Limiter respaldado por Redis opcional (`backend/application/rate_limit.py`)
1. Leer `REDIS_URL` del entorno.
2. Si existe `REDIS_URL`, usar `redis.asyncio` con ventana deslizante (`INCR` + `EXPIRE`) por `{scope}:{key}` (`key` será `user:{id}` cuando exista auth o `ip` si es anónimo).
3. **Camino triste**: envolver Redis en `try/except Exception` → fallback automático al diccionario en memoria `_RL_HITS` para que una caída de Redis no deje la API inutilizable.

#### Paso E.3 — Logging JSON + `X-Request-ID` Middleware en `backend/main.py`
1. Agregar middleware HTTP (`@app.middleware("http")`) que:
   - Lea o genere `request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]`.
   - Mida `start = time.perf_counter()`.
   - Añada `response.headers["X-Request-ID"] = request_id`.
   - Loguee ruta, status y duración (`ms`).
   - **Nota SSE**: en middleware HTTP de Starlette/FastAPI (`call_next`), no leer `response.body`; solo añadir `X-Request-ID` al `response.headers` devuelto por `call_next` (compatible con `StreamingResponse`).

---

## Fase F: Testing Frontend (Vitest), Docker y CI/CD

### Paso a paso

#### Paso F.1 — Configurar Vitest en `frontend/`
1. Instalar devDependencies:
   ```powershell
   Push-Location frontend
   npm install -D vitest @testing-library/react @testing-library/jest-dom jsdom
   Pop-Location
   ```
2. Añadir `"test": "vitest run"` en `frontend/package.json`.
3. Crear tests en `frontend/src/hooks/__tests__/useJobSearch.test.ts`:
   - `handleSearch` permite buscar sin `keywords` cuando `cvId` existe.
   - `handleLoadMore` envía `page_size: 20` y `start: postings.length`.
   - Manejo de errores `503` (`throttled`) y `404` (`cv_expired` limpia `cvId`).

#### Paso F.2 — `Dockerfile` y `docker-compose.yml` en la raíz
- `backend/Dockerfile`: base `python:3.12-slim`, instalar dependencias de sistema (`libpango`, `libnss3`, etc. para Playwright/Typst), copiar `requirements.txt`, `pip install`, `playwright install chromium`, exponer puerto `8000`, `HEALTHCHECK` contra `http://localhost:8000/api/health`.
- `frontend/Dockerfile`: multi-stage `node:20-alpine` (`npm run build`) → `nginx:alpine` sirviendo `/usr/share/nginx/html` y proxying `/api/` hacia `http://backend:8000`.

#### Paso F.3 — Workflow GitHub Actions (`.github/workflows/ci.yml`)
Ejecutar en cada `push` y `pull_request`:
1. Job `backend`: Python 3.12, instalar `backend/requirements.txt`, correr `pytest -q` (desde `backend/`).
2. Job `frontend`: Node 20, `npm ci`, `npm run lint`, `npm run build`, `npm test`.
