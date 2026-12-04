"""
backend.domain.job_modality
===========================

Deterministic work-modality detection for a job posting: ``remote``,
``hybrid``, ``onsite`` or ``unknown``.

It runs on the text a provider already returned (title, location,
description, criteria), so filtering a whole result list costs no LLM call
and no extra request. ``unknown`` is a first-class answer: a posting whose
modality cannot be established is never reported as on-site.

The wording of the Colombian market
-----------------------------------
The Colombian boards publish the modality as a single label, and
"Presencial y remoto" is their way of saying *hybrid*: the company offers
both. A label that names the two modalities joined by an **inclusive**
conjunction is therefore a hybrid marker, in either order and in any of
the usual separators ("Presencial y remoto", "Remoto y presencial",
"Presencial/Remoto", "Presencial, remoto", "Presencial y/o remoto").

A pair joined by an **exclusive** conjunction ("remoto o presencial")
offers a choice instead: it stays contradictory, and the answer is
``unknown``. So does a text that mentions one modality in one sentence
and the other in another one: those are not the same label.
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

#: The separator between the two modalities of a hybrid label. It has to
#: be an inclusive one ("presencial y remoto"): "remoto o presencial"
#: offers a choice and is not a hybrid scheme.
_HYBRID_JOIN = r"(?:\s*[/&+,-]\s*|\s+(?:y|e|and)\s*/?\s*(?:or\s+|o\s+)?)"

_HYBRID_PAIR_RE = re.compile(
    r"\b(?:presencial|onsite|on-site)\b"
    + _HYBRID_JOIN
    + r"\b(?:remot[oa]s?|remote|teletrabajo|wfh)\b"
    r"|"
    r"\b(?:remot[oa]s?|remote|teletrabajo|wfh)\b"
    + _HYBRID_JOIN
    + r"\b(?:presencial|onsite|on-site)\b",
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

    An explicit hybrid marker wins. A label that names the two
    modalities together ("Presencial y remoto") is a hybrid too. Remote
    and on-site markers appearing together without a hybrid marker are
    contradictory, so the answer is ``unknown`` rather than a guess.
    """
    parts = [title or "", location or "", description or ""]
    if criteria:
        parts.extend(criteria.values())
    text = " ".join(part for part in parts if part)

    if _HYBRID_RE.search(text) or _HYBRID_PAIR_RE.search(text):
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
