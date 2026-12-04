"""
backend.domain.job_modality
===========================

Deterministic work-modality detection for a job posting: ``remote``,
``hybrid``, ``onsite`` or ``unknown``.

It runs on the text a provider already returned (title, location,
description, criteria), so filtering a whole result list costs no LLM call
and no extra request. ``unknown`` is a first-class answer: a posting whose
modality cannot be established is never reported as on-site.
"""

from __future__ import annotations

import re
from typing import Mapping

MODALITY_REMOTE = "remote"
MODALITY_HYBRID = "hybrid"
MODALITY_ONSITE = "onsite"
MODALITY_UNKNOWN = "unknown"

_REMOTE_RE = re.compile(
    r"\b(?:remot[oa]s?|remote|teletrabajo|wfh)\b"
    r"|work from home|from home|desde casa|home office",
    re.IGNORECASE,
)
_ONSITE_RE = re.compile(
    r"\b(?:presencial|onsite|on-site|in-office)\b|en sede|en oficina",
    re.IGNORECASE,
)
_HYBRID_RE = re.compile(
    r"\b(?:h[ií]brid[oa]s?|hybrid|semipresencial|semi-presencial|mixto)\b",
    re.IGNORECASE,
)


def detect_modality(
    *,
    title: str,
    location: str,
    description: str | None = None,
    criteria: Mapping[str, str] | None = None,
) -> str:
    """Return the posting's work modality.

    An explicit hybrid marker wins. Remote and on-site markers appearing
    together without a hybrid marker are contradictory, so the answer is
    ``unknown`` rather than a guess.
    """
    parts = [title or "", location or "", description or ""]
    if criteria:
        parts.extend(criteria.values())
    text = " ".join(part for part in parts if part)

    if _HYBRID_RE.search(text):
        return MODALITY_HYBRID

    is_remote = bool(_REMOTE_RE.search(text))
    is_onsite = bool(_ONSITE_RE.search(text))

    if is_remote and is_onsite:
        return MODALITY_UNKNOWN
    if is_remote:
        return MODALITY_REMOTE
    if is_onsite:
        return MODALITY_ONSITE
    return MODALITY_UNKNOWN


__all__ = [
    "MODALITY_HYBRID",
    "MODALITY_ONSITE",
    "MODALITY_REMOTE",
    "MODALITY_UNKNOWN",
    "detect_modality",
]
