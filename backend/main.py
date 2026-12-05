import os
import sys
import io
import logging
from time import monotonic

# Force UTF-8 stdout/stderr on Windows so print() with non-ASCII chars
# (emojis, accented chars, etc.) does not raise UnicodeEncodeError against
# the default cp1252 codec. Skipped under pytest so re-importing this module
# in tests does not leak wrapped streams past the test's captured buffers.
if sys.platform == "win32" and os.getenv("DISABLE_STDIO_REWRAP") != "1" and "pytest" not in sys.modules:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace", line_buffering=True)

from fastapi import FastAPI, HTTPException, Request


_logger = logging.getLogger(__name__)
from fastapi.middleware.cors import CORSMiddleware

# Hexagonal split: section delegates to dedicated modules.
from adapters.storage.filesystem_storage import FilesystemStorage
from routes.assets_router import build_assets_router


# Backward-compatible wrapper for the photo-upload helper. The real
# implementation lives in ``photo_helpers.save_photo``; the storage
# adapter (``FilesystemStorage.save_photo``) also wraps the same helper.
# Kept here so the existing ``generate_resume`` endpoint signature
# (`_persist_uploaded_photo(photo)`) still resolves without a sweeping
# refactor of every endpoint.
#
# Defined further down (after ``_save_photo`` is imported and
# ``_PHOTOS_DIR`` is set) so the closure captures names that already
# exist when the function is called. Defining the function above its
# dependencies relies on Python's late binding to work — fine at
# runtime, but fragile if a test exercises a partial module load.
from slowapi import Limiter

# Rate-limit implementation lives in ``application.rate_limit`` so routers
# can import it at module top (no circular import). The function and the
# in-process counter are re-exported below for backwards compatibility —
# ``from main import enforce_rate_limit`` and ``from main import _RL_HITS``
# keep working for callers that pre-date the split.
from application.rate_limit import (
    enforce_rate_limit,
    _RL_HITS,  # noqa: F401  — re-exported for tests + introspection
)

from slowapi.util import get_remote_address


from dotenv import load_dotenv

load_dotenv()

app = FastAPI()

# CORS: defaults to local Vite dev origins; override with a comma-separated
# CORS_ALLOWED_ORIGINS env var when deploying behind a tunnel or production
# frontend. We deliberately do NOT use a wildcard: combined with the previous
# path-traversal bug in /api/download it would expose any file the server
# process can read to any origin on the public internet.
_cors_origins_raw = os.getenv(
    "CORS_ALLOWED_ORIGINS",
    "http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173,"
    "http://localhost:4173,http://127.0.0.1:4173",
)
_cors_origins = [o.strip() for o in _cors_origins_raw.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    allow_credentials=False,
)

# Rate limiting: protect LLM-expensive endpoints from runaway scripts that
# could drain the user's API quota.
#
# IMPORTANT: we intentionally do NOT use ``SlowAPIASGIMiddleware`` here.
# That middleware tries to inject rate-limit response headers AFTER the
# handler starts producing the response. With SSE endpoints
# (``/api/generate``, ``/api/analyze-ats``, ``/api/render-from-yaml``)
# the response has already started streaming by the time the middleware
# tries to mutate headers — the browser sees a corrupt response
# (``net::ERR_FAILED`` in DevTools) and the SSE connection drops. This is
# a documented limitation of slowapi + Starlette SSE.
#
# We also do NOT use ``@limiter.limit(...)`` decorators on the handlers
# themselves, because FastAPI re-registers the route after our composition
# root wires the routers — the decorator loses its closure and the check
# never runs.
#
# Instead, every LLM-expensive endpoint (and the ``/api/clear-cache`` shim
# inside ``routes.assets_router``) calls ``await enforce_rate_limit``
# explicitly with a unique ``scope`` label. The helper uses slowapi's
# ``Limiter`` only as a config object (for the ``enabled`` flag and key
# function); the real limit check is a tiny in-process dict kept in
# ``_RL_HITS`` — no middleware, no decorator, full control of the
# exception type (``HTTPException(429)``).
_rl_default = os.getenv("RATE_LIMIT_DEFAULT", "5/minute")
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[_rl_default],
    enabled=os.getenv("RATELIMIT_ENABLED", "1") != "0",
)
app.state.limiter = limiter  # kept for backward-compat introspection in tests

# --- Module-level paths (kept for backward compat with tests + scripts) ---
# The values now live in ``application.paths`` so routers can import them
# at module top (completing the MP-02 circular-import cleanup). The
# underscores in front of the re-export names preserve the historical
# names that tests + external scripts rely on.
from application.paths import (
    JOBS_DB_PATH as _JOBS_DB_PATH,  # noqa: F401  — re-exported
    OUTPUT_DIR as _OUTPUT_DIR,  # noqa: F401  — re-exported
    PHOTOS_DIR as _PHOTOS_DIR,  # noqa: F401  — re-exported
)


async def _persist_uploaded_photo(photo):
    """Backward-compatible wrapper around ``photo_helpers.persist_uploaded_photo``.

    Defined here so callers using the legacy ``from main import
    _persist_uploaded_photo`` pattern (and the
    ``tests/test_persist_uploaded_photo.py``) keep their no-arg
    signature. New code should import ``persist_uploaded_photo`` from
    ``photo_helpers`` directly and pass the photos dir explicitly.
    """
    from photo_helpers import persist_uploaded_photo

    return await persist_uploaded_photo(photo, _PHOTOS_DIR)

# --- Composition root: wire adapters into routes ---
# This is where the hexagonal architecture becomes concrete: every use case
# receives its adapters via the router factory, never via global imports.
_storage = FilesystemStorage(_OUTPUT_DIR, _PHOTOS_DIR)
app.include_router(build_assets_router(_storage))

# /api/design-options: the themes + accent palettes the UI offers. Read-only
# catalogue, no DI required.
from routes.design_router import build_design_router
app.include_router(build_design_router())

# Single LLM orchestrator shared across all LLM-backed services. Building it
# is expensive (loads openai / google.generativeai SDKs) so we do it once at
# module-init and pass the instance to every service that needs LLM.
from application.services.llm_orchestrator import LLMOrchestrator
from adapters.llm.factory import build_llm_providers
_llm_orchestrator = LLMOrchestrator(build_llm_providers())

# Audit service: shared by /api/analyze-ats, /api/analyze-yaml, and the
# generation pipeline's auto re-audit (REQ-4). Wires a PyMuPDF parser so
# the ``audit_pdf`` path can extract text from a freshly uploaded resume.
from application.services.audit_service import AuditService
from adapters.parser.pymupdf_adapter import PyMuPDFParser
_audit_service = AuditService(_llm_orchestrator, PyMuPDFParser())

# /api/analyze-ats: the frontend-driven audit endpoint.
from routes.audit_router import build_audit_router
app.include_router(build_audit_router(_audit_service))

# YAML editor (render-from-yaml, analyze-yaml, repair-yaml): DI of the
# LLM-backed repair service + the storage for output path resolution.
# The audit_service is also injected so analyze-yaml can delegate.
from application.services.yaml_editor_service import YamlEditorService
from routes.yaml_editor_router import build_yaml_editor_router
_yaml_editor_service = YamlEditorService(_llm_orchestrator)
app.include_router(
    build_yaml_editor_router(
        _yaml_editor_service, _storage, audit_service=_audit_service
    )
)

# /api/generate: the SSE streaming CV generation pipeline. DI of the
# service (orchestrates the full LLM cascade + render) + storage (output
# path resolution) + audit_service (for the auto re-audit on translation).
from application.services.generation_service import GenerationService
from routes.generate_router import build_generate_router
_generation_service = GenerationService(_storage, _llm_orchestrator, _audit_service)
app.include_router(build_generate_router(_generation_service, _storage))

# /api/cover-letter: generates a cover letter from the same resume + JD the
# CV pipeline uses, reusing the same LLM orchestrator and the same
# PyMuPDF parser. It is a separate endpoint (not a flag on /api/generate)
# because the prompt, the response contract and the rate-limit budget are
# all different — a letter is a narrative, a CV is a structured document.
# The renderer + storage let it also produce a PDF with the same design
# language and accent palettes as the CV.
from adapters.renderer.cover_letter_adapter import CoverLetterAdapter
from application.services.cover_letter_service import CoverLetterService
from routes.cover_letter_router import build_cover_letter_router
_cover_letter_service = CoverLetterService(
    _llm_orchestrator,
    PyMuPDFParser(),
    storage=_storage,
    renderer=CoverLetterAdapter(),
)
app.include_router(build_cover_letter_router(_cover_letter_service))

# /api/jobs/search + /api/jobs/{job_id}: vacancy search. DI of the search
# service, which owns the provider chain, the result cache and the
# deterministic filters. The cache TTL is configurable because the guest
# provider is throttled per IP.
#
# The same router also serves the CV flow: /api/jobs/cv stores the text of
# the uploaded CV (in memory, short-lived), /api/jobs/search ranks the
# postings against that CV and /api/jobs/match explains the choice of one
# posting with the LLM orchestrator.
from adapters.jobs.factory import build_job_search_providers
from application.services.cv_text_store import CvTextStore
from application.services.job_alert_service import (
    DEFAULT_POLL_INTERVAL_SECONDS,
    JobAlertService,
)
from application.services.job_cache_store import JobCacheStore
from application.services.job_match_service import JobMatchService
from application.services.job_search_service import JobSearchService
from application.services.saved_search_store import SavedSearchStore
from routes.jobs_router import build_jobs_router

try:
    _jobs_cache_ttl = float(os.getenv("JOBS_CACHE_TTL_SECONDS", "3600"))
except ValueError:
    _jobs_cache_ttl = 3600.0
_job_cache_store = JobCacheStore(_JOBS_DB_PATH)
_job_search_service = JobSearchService(
    build_job_search_providers(),
    cache_ttl_seconds=_jobs_cache_ttl,
    per_provider_limit=50,
    cache_store=_job_cache_store,
)
# The CV text lives only in memory, between the upload and the match.
_cv_text_store = CvTextStore()
# The deep match reuses the shared LLM orchestrator and the same search
# service the router uses, so there is one source of truth for postings.
_job_match_service = JobMatchService(
    llm=_llm_orchestrator,
    search_service=_job_search_service,
    cv_store=_cv_text_store,
)

# Saved searches and the new-vacancy alerts (specs S12, S13).
#
# The saved searches live in SQLite (``JOBS_DB_PATH``) because the
# moment of the last poll has to survive a restart of the backend: the
# polling floor is computed from it, and a floor that forgets on every
# restart would hammer the provider exactly when it limits per IP.
#
# ``JOB_ALERTS_ENABLED=0`` switches the polling off; the floor itself
# is configurable with ``JOB_ALERT_POLL_INTERVAL_SECONDS`` (one hour by
# default).
_saved_search_store = SavedSearchStore(_JOBS_DB_PATH)
try:
    _job_alert_poll_interval = int(
        os.getenv("JOB_ALERT_POLL_INTERVAL_SECONDS", str(DEFAULT_POLL_INTERVAL_SECONDS))
    )
except ValueError:
    _job_alert_poll_interval = DEFAULT_POLL_INTERVAL_SECONDS
_job_alert_service = JobAlertService(
    store=_saved_search_store,
    search_service=_job_search_service,
    poll_interval_seconds=_job_alert_poll_interval,
    enabled=os.getenv("JOB_ALERTS_ENABLED", "1") != "0",
)
app.include_router(
    build_jobs_router(
        _job_search_service,
        cv_store=_cv_text_store,
        match_service=_job_match_service,
        storage=_storage,
        parser=PyMuPDFParser(),
        saved_search_store=_saved_search_store,
        alert_service=_job_alert_service,
    )
)


@app.get("/")
def read_root():
    return {"status": "AI Resume Backend is running OK!"}


def extract_text(file_path: str) -> str:
    """Backward-compatible wrapper around the PyMuPDFParser adapter."""
    return _get_resume_parser().extract_text(file_path)


def _extract_header_from_pdf_text(resume_text: str) -> dict:
    """Backward-compatible wrapper around the PyMuPDFParser adapter."""
    return _get_resume_parser().extract_header(resume_text)


_RESUME_PARSER = None


def _get_resume_parser():
    """Lazy accessor for the parser adapter. Lazy so module import doesn't
    pull ``adapters.parser.pymupdf_adapter`` (and its ``fitz`` dependency)
    into the test-suite import graph before tests have a chance to
    monkeypatch env vars. The first call instantiates; subsequent calls
    reuse the same instance."""
    global _RESUME_PARSER
    if _RESUME_PARSER is None:
        from adapters.parser.pymupdf_adapter import PyMuPDFParser

        _RESUME_PARSER = PyMuPDFParser()
    return _RESUME_PARSER


async def call_llm_api(prompt_text: str) -> str:
    """Backward-compatible wrapper that delegates to the LLM orchestrator.

    The cascade logic that used to live here (try OpenAI-Compatible,
    fall back to Gemini, fall back to DeepSeek direct) now lives in
    ``application.services.llm_orchestrator.LLMOrchestrator``. Each
    provider is its own adapter under ``adapters/llm/``; the
    orchestrator owns the fallback policy and timeouts.

    We delegate to the module-level ``_llm_orchestrator`` singleton
    (built once at app startup, lines 173-178) so we don't re-construct
    the provider cascade on every call. Each provider adapter loads
    its SDK / reads env vars / opens an HTTP client at init — that work
    is expensive and was previously duplicated on every LLM call.
    """
    return await _llm_orchestrator.complete(prompt_text)


# In-memory cache to avoid re-extracting LinkedIn on every refinement pass.
# key: linkedin_url, value: extracted text. Now owned by LinkedInService;
# the module-level dict is kept here so the public function signature
# and cache-key semantics are preserved across the refactor.
_linkedin_cache: dict = {}


async def extract_linkedin_profile_data(linkedin_url: str) -> str:
    """Backward-compatible wrapper that closes over the composition-root
    defaults (the ``call_llm_api`` singleton + the module-level
    ``_linkedin_cache``) and delegates to the canonical implementation
    in :func:`application.services.linkedin_service.extract_linkedin_profile_data`.

    Credentials are read once at startup via ``load_dotenv()`` above. To
    rotate a LinkedIn provider key (ProxyCurl, etc.), restart the server
    — same contract as the LLM providers.
    """
    from application.services.linkedin_service import (
        extract_linkedin_profile_data as _extract,
    )

    _logger.info(
        "[LINKEDIN EXTRACTOR] Iniciando extraccion para: %s", linkedin_url
    )
    return await _extract(linkedin_url, llm_call=call_llm_api, cache=_linkedin_cache)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)


