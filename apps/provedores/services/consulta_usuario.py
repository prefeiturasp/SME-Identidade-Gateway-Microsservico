"""Regras de consulta de usuários independentes do provedor de identidade."""

from typing import Any

from apps.provedores.contratos import ProvedorIdentidade
from apps.provedores.excecoes import ConsultaUsuariosIndisponivelError


class UsuarioNaoEncontradoError(Exception):
    """O login informado não identifica uma conta."""

    def __init__(self, message: str = "Usuário não encontrado.") -> None:
        super().__init__(message)


def existe_email_em_outro_usuario(
    login: str,
    email: str,
    usuarios: ProvedorIdentidade,
) -> bool:
    """Verifica se o e-mail pertence a uma conta diferente da informada.

    Args:
        login: RF ou CPF do usuário que deve ser excluído da busca.
        email: E-mail completo a consultar.
        usuarios: Implementação das consultas ao provedor de identidade.

    Returns:
        True se outra conta possuir o e-mail; False caso contrário.

    Raises:
        UsuarioNaoEncontradoError: Se não for possível identificar a conta.
        ConsultaUsuariosIndisponivelError: Se o provedor de identidade falhar.
    """
    usuario_id = usuarios.obter_id_por_login(login)
    if usuario_id is None:
        raise UsuarioNaoEncontradoError

    return any(
        outro_id != usuario_id
        for outro_id in usuarios.listar_ids_por_email(email)
    )


def consultar_dados_usuario(
    login: str,
    usuarios: ProvedorIdentidade,
) -> dict[str, Any] | None:
    """Consulta os dados do usuário pelo login.

    Args:
        login: RF ou CPF do usuário a consultar.
        usuarios: Implementação das consultas ao provedor de identidade.

    Returns:
        Dicionário com os dados do usuário ou None se não encontrado.

    Raises:
        ConsultaUsuariosIndisponivelError: Se o provedor de identidade falhar.
    """
    try:
        return usuarios.consultar_dados_usuario(login)
    except Exception as e:
        raise ConsultaUsuariosIndisponivelError(
            f"Falha ao consultar dados do usuário: {e}"
        ) from e
