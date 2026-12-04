"""
backend.domain.job_language
===========================

Deterministic language detection for a job posting: ``es``, ``en`` or
``unknown``.

Search results carry only a title, which is far too short for the
document-level detector in :mod:`language`. So the title goes through a
small role-word heuristic, and the description — when a provider already
returned one — goes through :func:`language.detect_language`, which is
more accurate on long text.
"""

from __future__ import annotations

import re

from language import detect_language

LANGUAGE_SPANISH = "es"
LANGUAGE_ENGLISH = "en"
LANGUAGE_UNKNOWN = "unknown"

_ES_ROLE_WORDS = (
    "desarrollador",
    "desarrolladora",
    "analista",
    "ingeniero",
    "ingeniera",
    "programador",
    "programadora",
    "tecnico",
    "técnico",
    "auxiliar",
    "coordinador",
    "coordinadora",
    "especialista",
    "asistente",
    "ejecutivo",
    "ejecutiva",
    "operario",
    "supervisor",
    "lider",
    "líder",
)
_EN_ROLE_WORDS = (
    "developer",
    "engineer",
    "analyst",
    "programmer",
    "specialist",
    "designer",
    "architect",
    "manager",
    "consultant",
    "administrator",
    "intern",
)


def _role_word_pattern(words: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(re.escape(word) for word in words) + r")\b", re.IGNORECASE)


_ES_TITLE_RE = _role_word_pattern(_ES_ROLE_WORDS)
_EN_TITLE_RE = _role_word_pattern(_EN_ROLE_WORDS)


def detect_posting_language(title: str, description: str | None = None) -> str:
    """Return the posting's language, preferring the description.

    A title that names the role in both languages, or in neither, is
    ``unknown`` — the caller must not treat that as a match for a
    language filter.
    """
    if description:
        detected = detect_language(description)
        if detected != LANGUAGE_UNKNOWN:
            return detected

    if not title:
        return LANGUAGE_UNKNOWN

    is_spanish = bool(_ES_TITLE_RE.search(title))
    is_english = bool(_EN_TITLE_RE.search(title))
    if is_spanish and is_english:
        return LANGUAGE_UNKNOWN
    if is_spanish:
        return LANGUAGE_SPANISH
    if is_english:
        return LANGUAGE_ENGLISH
    return LANGUAGE_UNKNOWN


__all__ = [
    "LANGUAGE_ENGLISH",
    "LANGUAGE_SPANISH",
    "LANGUAGE_UNKNOWN",
    "detect_posting_language",
]
