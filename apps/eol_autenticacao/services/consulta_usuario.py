"""Regras de consulta de usuários independentes do provedor de identidade."""

from typing import Any

from apps.provedores.contratos import ProvedorIdentidade
from apps.provedores.excecoes import (
    ConsultaUsuariosIndisponivelError,
    ProvedorIndisponivelError,
)
from apps.provedores.fabrica import obter_provedor_identidade


class UsuarioNaoEncontradoError(Exception):
    """O login informado não identifica uma conta."""

    def __init__(self, message: str = "Usuário não encontrado.") -> None:
        super().__init__(message)


def _obter_provedor() -> ProvedorIdentidade:
    """Cria o provedor configurado e traduz falhas na inicialização."""
    try:
        return obter_provedor_identidade()
    except ProvedorIndisponivelError as erro:
        raise ConsultaUsuariosIndisponivelError from erro


def validar_conta(id_conta: str, login: str) -> bool:
    """Confirma que o login exato ainda identifica a mesma conta ativa.

    Args:
        id_conta: Identificador da conta no provedor de identidade.
        login: Nome de usuário a consultar no provedor.

    Returns:
        True se a conta encontrada estiver ativa e tiver o ID informado.
        False se estiver ausente, inativa ou tiver outro ID.

    Raises:
        ProvedorIndisponivelError: Se o provedor não puder ser carregado
            ou a consulta da conta falhar.
    """
    conta = obter_provedor_identidade().buscar_usuario_por_login(login)
    return conta is not None and conta.ativo and conta.id == id_conta


def existe_email_em_outro_usuario(
    login: str,
    email: str,
) -> bool:
    """Verifica se o e-mail pertence a uma conta diferente da informada.

    Args:
        login: RF ou CPF do usuário que deve ser excluído da busca.
        email: E-mail completo a consultar.

    Returns:
        True se outra conta possuir o e-mail; False caso contrário.

    Raises:
        UsuarioNaoEncontradoError: Se não for possível identificar a conta.
        ConsultaUsuariosIndisponivelError: Se o provedor de identidade falhar.
    """
    usuarios = _obter_provedor()
    usuario_id = usuarios.obter_id_por_login(login)
    if usuario_id is None:
        raise UsuarioNaoEncontradoError

    return any(
        outro_id != usuario_id
        for outro_id in usuarios.listar_ids_por_email(email)
    )


def consultar_dados_usuario(
    login: str,
) -> dict[str, Any] | None:
    """Consulta os dados do usuário pelo login.

    Args:
        login: RF ou CPF do usuário a consultar.

    Returns:
        Dicionário com os dados do usuário ou None se não encontrado.

    Raises:
        ConsultaUsuariosIndisponivelError: Se o provedor de identidade falhar.
    """
    usuarios = _obter_provedor()
    try:
        return usuarios.consultar_dados_usuario(login)
    except Exception as e:
        raise ConsultaUsuariosIndisponivelError(
            f"Falha ao consultar dados do usuário: {e}"
        ) from e
