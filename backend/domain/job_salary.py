"""
backend.domain.job_salary
=========================

Normalizes the salary and the contract type the Colombian boards publish.

The boards write the salary the way the country writes money: the peso
sign, the thousands separated by dots, the decimals after a comma, and
sometimes the amount in millions ("$5 a $7 millones"). The contract type
comes as the wording the company chose ("Término indefinido", "Por obra
o labor"), which the rest of the application cannot compare.

Both functions are pure: they read a text and answer, they never touch
the network, the clock or the disk.

The salary
----------
``parse_cop_salary`` answers the range a text names, in pesos:

    "$ 1.750.000 a $ 2.000.000, "   -> (1750000, 2000000)
    "$ 2.600.000,00 (Mensual)"       -> (2600000, 2600000)
    "$5 a $7 millones"               -> (5000000, 7000000)
    "$ 1.750.905"                    -> (1750905, 1750905)
    "Salario a convenir"             -> None

A text that names no amount answers ``None``: the salary is not known,
not zero. A text that names one amount answers it twice (the minimum and
the maximum are the same). A text that names a range with only one side
("$ 2.000.000 a convenir") answers the side it knows and ``None`` for the
other one.

The contract
------------
``normalize_contract`` answers one of six values:

    termino_fijo             "Término fijo", "Contrato a término fijo"
    termino_indefinido      "Término indefinido"
    obra_o_labor            "Por obra o labor"
    prestacion_de_servicios "Prestación de servicios"
    aprendizaje             "Aprendizaje", "Contrato de aprendizaje"
    unknown                 anything else

``unknown`` is a first-class answer: a contract the wording does not
name is never reported as one of the five known ones.
"""

from __future__ import annotations

import re
import unicodedata

CONTRACT_TERMINO_FIJO = "termino_fijo"
CONTRACT_TERMINO_INDEFINIDO = "termino_indefinido"
CONTRACT_OBRA_O_LABOR = "obra_o_labor"
CONTRACT_PRESTACION_DE_SERVICIOS = "prestacion_de_servicios"
CONTRACT_APRENDIZAJE = "aprendizaje"
CONTRACT_UNKNOWN = "unknown"

#: Every contract type the normalizer can answer.
CONTRACT_TYPES: tuple[str, ...] = (
    CONTRACT_TERMINO_FIJO,
    CONTRACT_TERMINO_INDEFINIDO,
    CONTRACT_OBRA_O_LABOR,
    CONTRACT_PRESTACION_DE_SERVICIOS,
    CONTRACT_APRENDIZAJE,
    CONTRACT_UNKNOWN,
)

#: The peso sign. A text without it does not name an amount.
_PESO = "$"

#: A figure the peso sign marks: "1.750.000" or "2.600.000,00".
_PESO_FIGURE_RE = re.compile(r"\$\s*(\d[\d.]*(?:,\d+)?)")

#: A figure without the peso sign, used only when the text names the
#: millions ("$5 a $7 millones" keeps its sign, "5 a 7 millones" does
#: not).
_PLAIN_FIGURE_RE = re.compile(r"(?<![\d.,])(\d[\d.]*(?:,\d+)?)")

#: The words that make a number a multiple of a million.
_MILLION_RE = re.compile(r"\bmillones?\b")

#: The words that open the second half of a range.
_RANGE_MARKER_RE = re.compile(r"\b(?:a|hasta|to)\b")


def _fold(text: str) -> str:
    """Lowercase a text and drop its accents."""
    decomposed = unicodedata.normalize("NFD", text)
    without_accents = "".join(
        character for character in decomposed if unicodedata.category(character) != "Mn"
    )
    return without_accents.lower()


def _parse_figure(token: str) -> int:
    """Return the pesos a figure of a Colombian amount names.

    The country writes the thousands with a dot and the decimals with a
    comma ("2.600.000,00"), so the dot is dropped and the comma is the
    decimal separator.
    """
    text = token.strip()
    if "," in text:
        head, _, tail = text.partition(",")
        head = head.replace(".", "")
        tail = tail.replace(".", "")
        if not head.isdigit():
            return 0
        if not tail.isdigit():
            return int(head)
        return int(round(float(f"{head}.{tail}")))
    digits = text.replace(".", "")
    if not digits.isdigit():
        return 0
    return int(digits)


def parse_cop_salary(text: str | None) -> tuple[int | None, int | None] | None:
    """Return the salary range a text names, in pesos.

    ``None`` means the text names no amount: the salary is unknown, not
    zero. A single amount is answered as a range whose two sides are the
    same; a range with only one side answered keeps the side it knows and
    answers ``None`` for the other one.
    """
    if not text:
        return None

    folded = _fold(text)
    has_peso = _PESO in folded
    is_million = bool(_MILLION_RE.search(folded))
    if not has_peso and not is_million:
        # No peso sign and no millions: the text names no amount.
        return None

    pattern = _PESO_FIGURE_RE if has_peso else _PLAIN_FIGURE_RE
    multiplier = 1_000_000 if is_million else 1

    figures: list[tuple[int, int]] = []
    for match in pattern.finditer(folded):
        value = _parse_figure(match.group(1)) * multiplier
        if value > 0:
            figures.append((match.start(), value))

    if not figures:
        return None
    if len(figures) == 1:
        position, value = figures[0]
        marker = _RANGE_MARKER_RE.search(folded)
        if marker is None:
            return (value, value)
        if marker.start() < position:
            # "hasta $ 2.000.000": the amount is the maximum.
            return (None, value)
        # "$ 2.000.000 a convenir": the amount is the minimum.
        return (value, None)

    values = [value for _position, value in figures]
    return (min(values), max(values))


def format_cop(value: int) -> str:
    """Return a peso amount the way Colombia writes it: ``$ 1.750.000``."""
    return f"{_PESO} {value:,}".replace(",", ".")


def format_cop_salary(salary: tuple[int | None, int | None] | None) -> str | None:
    """Return a salary range the way a Colombian board writes it.

    ``None`` for a salary that is not known, so a caller never shows an
    amount it does not have.
    """
    if salary is None:
        return None
    low, high = salary
    if low is None and high is None:
        return None
    if low is None:
        return format_cop(high)  # type: ignore[arg-type]
    if high is None:
        return format_cop(low)
    if low == high:
        return format_cop(low)
    return f"{format_cop(low)} a {format_cop(high)}"


def normalize_contract(text: str | None) -> str:
    """Return the contract type a text names.

    The answer is one of :data:`CONTRACT_TYPES`. The wording of the
    Colombian boards is matched without case and without accents, so
    "TÉRMINO INDEFINIDO" and "Termino Indefinido" are the same contract.
    A text that names no known contract answers ``unknown``.
    """
    if not text:
        return CONTRACT_UNKNOWN

    folded = _fold(text)

    if "aprendiz" in folded or "practicante" in folded or "pasante" in folded:
        return CONTRACT_APRENDIZAJE
    if "prestacion de servicios" in folded or "prestacion" in folded:
        return CONTRACT_PRESTACION_DE_SERVICIOS
    if "obra" in folded:
        return CONTRACT_OBRA_O_LABOR
    if "indefinido" in folded:
        return CONTRACT_TERMINO_INDEFINIDO
    if "fijo" in folded or "determinado" in folded:
        return CONTRACT_TERMINO_FIJO
    return CONTRACT_UNKNOWN


__all__ = [
    "CONTRACT_APRENDIZAJE",
    "CONTRACT_OBRA_O_LABOR",
    "CONTRACT_PRESTACION_DE_SERVICIOS",
    "CONTRACT_TERMINO_FIJO",
    "CONTRACT_TERMINO_INDEFINIDO",
    "CONTRACT_TYPES",
    "CONTRACT_UNKNOWN",
    "format_cop",
    "format_cop_salary",
    "normalize_contract",
    "parse_cop_salary",
]
