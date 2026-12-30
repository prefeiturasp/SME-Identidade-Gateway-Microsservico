"""Testes dos utilitários gerais do módulo core."""

import pytest

from apps.core.utils import capturar_somente_numeros_em_string


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("123.456.789-01", "12345678901"),
        ("RF 1234567", "1234567"),
        ("abc", ""),
        ("", ""),
        ("0012", "0012"),
    ],
)
def test_capturar_somente_numeros_em_string(valor: str, esperado: str) -> None:
    """Mantém apenas os dígitos, preservando zeros à esquerda."""
    assert capturar_somente_numeros_em_string(valor) == esperado
