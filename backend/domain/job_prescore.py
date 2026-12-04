"""
backend.domain.job_prescore
===========================

Deterministic pre-score between a posting title and a CV text.

It exists so a whole result list can be ordered by match without an LLM
call per posting: providers are throttled per IP, and a deep match costs
tokens. The score is a keyword-overlap ratio over the title, so it is a
ranking hint, not a judgement — the deep match is what explains a fit.

Function words and role words are excluded: every posting names a role,
so "developer" or "ingeniero" says nothing about how well this CV fits.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.\-]*")

_FUNCTION_WORDS = frozenset({
    # Spanish
    "de", "del", "la", "las", "el", "los", "un", "una", "uno", "y", "o", "u",
    "en", "con", "por", "para", "sin", "sobre", "entre", "como", "que",
    # English
    "the", "of", "and", "or", "in", "on", "at", "to", "for", "with", "a", "an",
    "from", "by", "as", "is", "are",
})

_ROLE_WORDS = frozenset({
    "developer", "developers", "engineer", "engineers", "analyst", "analysts",
    "programmer", "specialist", "manager", "architect", "designer",
    "consultant", "administrator", "intern", "senior", "junior", "lead",
    "desarrollador", "desarrolladora", "ingeniero", "ingeniera", "analista",
    "programador", "programadora", "especialista", "tecnico", "técnico",
    "coordinador", "coordinadora", "asistente", "auxiliar", "supervisor",
    "operario", "ejecutivo", "ejecutiva", "lider", "líder",
})

_MIN_TOKEN_LENGTH = 3


@dataclass(frozen=True)
class Prescore:
    """Pre-score of one posting against one CV.

    ``matched_keywords`` and ``missing_keywords`` exist so the UI can
    show why a posting ranked where it did.
    """

    score: int
    matched_keywords: tuple[str, ...]
    missing_keywords: tuple[str, ...]


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _keywords(text: str) -> list[str]:
    """Return the meaningful tokens of ``text``, in order, without repeats."""
    keywords: list[str] = []
    seen: set[str] = set()
    for token in _TOKEN_RE.findall(_strip_accents(text).lower()):
        if len(token) < _MIN_TOKEN_LENGTH:
            continue
        if token in _FUNCTION_WORDS or token in _ROLE_WORDS:
            continue
        if token in seen:
            continue
        seen.add(token)
        keywords.append(token)
    return keywords


def prescore_title(title: str, cv_text: str) -> Prescore:
    """Score how much of ``title`` the CV already covers (0-100)."""
    title_keywords = _keywords(title or "")
    if not title_keywords:
        return Prescore(score=0, matched_keywords=(), missing_keywords=())

    cv_tokens = set(_keywords(cv_text or ""))
    matched = tuple(keyword for keyword in title_keywords if keyword in cv_tokens)
    missing = tuple(keyword for keyword in title_keywords if keyword not in cv_tokens)
    score = round(100 * len(matched) / len(title_keywords))
    return Prescore(score=score, matched_keywords=matched, missing_keywords=missing)


__all__ = ["Prescore", "prescore_title"]
