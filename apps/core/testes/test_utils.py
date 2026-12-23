"""Testes dos utilitários gerais do módulo core."""

import pytest

from apps.core.utils import (
    capturar_somente_numeros_em_string,
    prepara_senha_padrao_sgp,
)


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


@pytest.mark.parametrize(
    ("complemento", "esperado"),
    [
        ("1234567", "Sgp4567"),
        ("00123456789", "Sgp6789"),
        ("1234", "Sgp1234"),
        ("12", "Sgp12"),
        ("", "Sgp"),
    ],
)
def test_prepara_senha_padrao_sgp(complemento: str, esperado: str) -> None:
    """Usa os quatro últimos caracteres, ou o complemento se for menor."""
    assert prepara_senha_padrao_sgp(complemento) == esperado
