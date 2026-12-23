"""Utilitários gerais para o módulo core."""


def capturar_somente_numeros_em_string(valor: str) -> str:
    """Retorna apenas os dígitos de uma string."""
    return "".join(caractere for caractere in valor if caractere.isdigit())
