"""
backend.domain.relative_age
===========================

Turns the human-readable posting age that job boards render ("Hace 4
minutos", "2 days ago") into a :class:`~datetime.timedelta`.

The unit is deliberately approximate for months and years (30 and 365
days): job boards do not expose an exact timestamp for old postings, and
the value is only used to order results and to show recency.
"""

from __future__ import annotations

import re
from datetime import timedelta

_MINUTE = 60
_HOUR = 60 * _MINUTE
_DAY = 24 * _HOUR
_WEEK = 7 * _DAY
_MONTH = 30 * _DAY
_YEAR = 365 * _DAY

_UNIT_SECONDS: dict[str, int] = {
    # Spanish
    "minuto": _MINUTE,
    "minutos": _MINUTE,
    "hora": _HOUR,
    "horas": _HOUR,
    "dia": _DAY,
    "dias": _DAY,
    "día": _DAY,
    "días": _DAY,
    "semana": _WEEK,
    "semanas": _WEEK,
    "mes": _MONTH,
    "meses": _MONTH,
    "ano": _YEAR,
    "anos": _YEAR,
    "año": _YEAR,
    "años": _YEAR,
    # English
    "minute": _MINUTE,
    "minutes": _MINUTE,
    "hour": _HOUR,
    "hours": _HOUR,
    "day": _DAY,
    "days": _DAY,
    "week": _WEEK,
    "weeks": _WEEK,
    "month": _MONTH,
    "months": _MONTH,
    "year": _YEAR,
    "years": _YEAR,
}

_WORD_NUMBERS: dict[str, int] = {"un": 1, "una": 1, "uno": 1, "one": 1}

_COUNT_AND_UNIT = re.compile(r"^(?P<count>\d+|[a-záéíóúñ]+)\s+(?P<unit>[a-záéíóúñ]+)$")
_LEADING_HACE = re.compile(r"^hace\s+")
_TRAILING_AGO = re.compile(r"\s+ago$")


def parse_relative_age(text: str | None) -> timedelta | None:
    """Return how long ago a posting was published, or ``None``.

    ``None`` means "not understood": callers must treat it as unknown
    rather than as "just now", so that an unparsed string never pushes a
    posting to the top of a recency-sorted list.
    """
    if not text:
        return None

    normalized = " ".join(text.lower().split())
    normalized = _LEADING_HACE.sub("", normalized)
    normalized = _TRAILING_AGO.sub("", normalized)

    match = _COUNT_AND_UNIT.match(normalized)
    if match is None:
        return None

    raw_count = match.group("count")
    if raw_count.isdigit():
        count = int(raw_count)
    else:
        count = _WORD_NUMBERS.get(raw_count)
        if count is None:
            return None

    seconds = _UNIT_SECONDS.get(match.group("unit"))
    if seconds is None:
        return None

    return timedelta(seconds=count * seconds)


__all__ = ["parse_relative_age"]
