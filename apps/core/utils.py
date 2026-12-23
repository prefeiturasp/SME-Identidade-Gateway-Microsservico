"""Utilitários gerais para o módulo core."""

from apps.core.constants import (
    TAMANHO_SUFIXO_SENHA_PADRAO_SGP,
    TEXTO_PREFIXO_SENHA_PADRAO_SGP,
)


def capturar_somente_numeros_em_string(valor: str) -> str:
    """Retorna apenas os dígitos de uma string."""
    return "".join(caractere for caractere in valor if caractere.isdigit())


def prepara_senha_padrao_sgp(complemento: str) -> str:
    """Prepara a senha padrão SGP para reinicialização de senha.

    Args:
        complemento: Complemento para a senha padrão (cpf ou rf).

    Returns:
        Senha padrão definida no contrato legado.
    """
    sufixo_senha = (
        complemento[-TAMANHO_SUFIXO_SENHA_PADRAO_SGP:]
        if len(complemento) >= TAMANHO_SUFIXO_SENHA_PADRAO_SGP
        else complemento
    )

    senha_padrao = f"{TEXTO_PREFIXO_SENHA_PADRAO_SGP}{sufixo_senha}"

    return senha_padrao
