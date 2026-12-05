"""
Tests for the normalizer of the Colombian salary and contract type.

The strings are the ones the boards publish, taken from the real cards
of Magneto365 and from the offers of Computrabajo. The functions are
pure: they never touch the network, the clock or the disk.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, ".")

from domain.job_salary import (
    CONTRACT_APRENDIZAJE,
    CONTRACT_OBRA_O_LABOR,
    CONTRACT_PRESTACION_DE_SERVICIOS,
    CONTRACT_TERMINO_FIJO,
    CONTRACT_TERMINO_INDEFINIDO,
    CONTRACT_UNKNOWN,
    format_cop,
    format_cop_salary,
    normalize_contract,
    parse_cop_salary,
)

MODULE_PATH = Path(__file__).resolve().parent.parent / "domain" / "job_salary.py"


# ---------------------------------------------------------------------------
# parse_cop_salary().
# ---------------------------------------------------------------------------


def test_a_range_of_two_amounts_is_read() -> None:
    """The board writes "$ 1.750.000 a $ 2.000.000, ": the dots are the
    thousands and the trailing comma is not part of the amount."""
    assert parse_cop_salary("$ 1.750.000 a $ 2.000.000, ") == (1750000, 2000000)


def test_a_single_amount_is_the_minimum_and_the_maximum() -> None:
    assert parse_cop_salary("$ 2.600.000,00 (Mensual)") == (2600000, 2600000)


def test_the_decimals_after_a_comma_are_the_cents() -> None:
    """The country writes the decimals after a comma, so "2.600.000,00"
    is two million six hundred thousand pesos."""
    assert parse_cop_salary("$ 2.600.000,00")[0] == 2600000


def test_an_amount_in_millions_is_read() -> None:
    assert parse_cop_salary("$5 a $7 millones") == (5000000, 7000000)


def test_a_single_amount_is_read() -> None:
    assert parse_cop_salary("$ 1.750.905") == (1750905, 1750905)


def test_an_amount_without_thousands_is_read() -> None:
    assert parse_cop_salary("$ 1750905") == (1750905, 1750905)


def test_a_text_without_an_amount_is_unknown() -> None:
    """The board writes "Salario a convenir" when there is no amount:
    the salary is unknown, not zero."""
    assert parse_cop_salary("Salario a convenir, ") is None


def test_an_empty_text_is_unknown() -> None:
    assert parse_cop_salary("") is None
    assert parse_cop_salary(None) is None


def test_a_text_without_the_peso_sign_is_unknown() -> None:
    """A number that is not a salary ("5 cupos") is not a salary."""
    assert parse_cop_salary("5 cupos disponibles") is None


def test_the_amounts_are_ordered() -> None:
    assert parse_cop_salary("$ 5.000.000 a $ 2.000.000") == (2000000, 5000000)


def test_a_range_with_only_a_minimum_keeps_the_side_it_knows() -> None:
    assert parse_cop_salary("$ 2.000.000 a convenir") == (2000000, None)


def test_a_range_with_only_a_maximum_keeps_the_side_it_knows() -> None:
    assert parse_cop_salary("hasta $ 2.000.000") == (None, 2000000)


def test_the_amount_is_read_without_accent_or_case() -> None:
    assert parse_cop_salary("$ 1.750.000 A $ 2.000.000") == (1750000, 2000000)


# ---------------------------------------------------------------------------
# format_cop_salary().
# ---------------------------------------------------------------------------


def test_a_range_is_written_the_way_the_boards_write_it() -> None:
    assert format_cop_salary((1750000, 2000000)) == "$ 1.750.000 a $ 2.000.000"


def test_a_single_amount_is_written_once() -> None:
    assert format_cop_salary((2600000, 2600000)) == "$ 2.600.000"


def test_an_unknown_salary_is_not_written() -> None:
    assert format_cop_salary(None) is None
    assert format_cop_salary((None, None)) is None


def test_an_amount_is_written_with_the_thousands_of_the_country() -> None:
    assert format_cop(1750905) == "$ 1.750.905"


# ---------------------------------------------------------------------------
# normalize_contract().
# ---------------------------------------------------------------------------


def test_the_contract_of_the_boards_is_read() -> None:
    assert normalize_contract("Término indefinido") == CONTRACT_TERMINO_INDEFINIDO
    assert normalize_contract("Término fijo") == CONTRACT_TERMINO_FIJO
    assert normalize_contract("Por obra o labor") == CONTRACT_OBRA_O_LABOR


def test_a_prestation_de_servicios_is_read() -> None:
    assert normalize_contract("Prestación de servicios") == CONTRACT_PRESTACION_DE_SERVICIOS


def test_an_aprendizaje_is_read() -> None:
    assert normalize_contract("Aprendizaje") == CONTRACT_APRENDIZAJE
    assert normalize_contract("Contrato de aprendizaje") == CONTRACT_APRENDIZAJE


def test_the_case_and_the_accents_do_not_matter() -> None:
    assert normalize_contract("TÉRMINO INDEFINIDO") == CONTRACT_TERMINO_INDEFINIDO
    assert normalize_contract("Termino Indefinido") == CONTRACT_TERMINO_INDEFINIDO
    assert normalize_contract("Prestacion de Servicios") == CONTRACT_PRESTACION_DE_SERVICIOS


def test_a_wording_the_board_uses_with_more_words_is_read() -> None:
    assert normalize_contract("Contrato a término indefinido") == CONTRACT_TERMINO_INDEFINIDO


def test_a_contract_that_is_not_known_is_unknown() -> None:
    assert normalize_contract("Vacante temporal sin contrato") == CONTRACT_UNKNOWN


def test_an_empty_contract_is_unknown() -> None:
    assert normalize_contract("") == CONTRACT_UNKNOWN
    assert normalize_contract(None) == CONTRACT_UNKNOWN


def test_every_answer_is_one_of_the_known_contracts() -> None:
    from domain.job_salary import CONTRACT_TYPES

    for text in ["Término fijo", "Por obra o labor", "Aprendizaje", "lo que sea"]:
        assert normalize_contract(text) in CONTRACT_TYPES


# ---------------------------------------------------------------------------
# The functions are pure.
# ---------------------------------------------------------------------------


def test_the_normalizer_does_not_read_anything_outside_its_arguments() -> None:
    """A normalizer that reads the network or the disk would make the
    provider untestable; the module must not even import a transport."""
    source = MODULE_PATH.read_text(encoding="utf-8")

    for forbidden in ("urllib", "socket", "requests", "http.client", "open("):
        assert forbidden not in source


def test_the_same_text_always_answers_the_same() -> None:
    for text in ["$ 1.750.000 a $ 2.000.000, ", "Salario a convenir", "Término fijo"]:
        first = (parse_cop_salary(text), normalize_contract(text))
        second = (parse_cop_salary(text), normalize_contract(text))
        assert first == second
