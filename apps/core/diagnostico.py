"""Diagnóstico das integrações sem mensagens ou dados de requisição."""

from collections.abc import Iterator
from traceback import walk_tb

from sme_sidecar_sdk import get_logger

logger = get_logger(__name__)


def cadeia_excecoes(erro: BaseException) -> Iterator[BaseException]:
    """Percorre as causas da falha sem repetir exceções encadeadas.

    Args:
        erro: Exceção capturada na fronteira da operação.

    Yields:
        Cada exceção, da mais externa à causa original.
    """
    atual: BaseException | None = erro
    visitadas: set[int] = set()
    while atual is not None and id(atual) not in visitadas:
        visitadas.add(id(atual))
        yield atual
        atual = atual.__cause__ or (
            None if atual.__suppress_context__ else atual.__context__
        )


def registrar_falha(
    operacao: str, erro: Exception, *, motivo: str = "integracao"
) -> None:
    """Registra a pilha do Gateway sem argumentos, mensagens ou variáveis.

    Args:
        operacao: Nome fixo da operação afetada.
        erro: Falha capturada, inclusive quando traduzida pelo serviço.
        motivo: Código de domínio sem dados fornecidos pelo usuário.
    """
    causas = list(cadeia_excecoes(erro))
    pilha = []
    status = None
    for causa in causas:
        codigo = getattr(causa, "response_code", None)
        if isinstance(codigo, int) and 100 <= codigo <= 599:
            status = codigo
        for quadro, linha in walk_tb(causa.__traceback__):
            modulo = quadro.f_globals.get("__name__", "")
            if modulo.startswith("apps."):
                pilha.append(f"{modulo}.{quadro.f_code.co_name}:{linha}")

    logger.error(
        "falha_integracao_gateway",
        operacao=operacao,
        motivo=motivo,
        causa=type(causas[-1]).__name__,
        excecoes=[type(exc).__name__ for exc in causas],
        pilha=pilha,
        upstream_status_code=status,
    )
