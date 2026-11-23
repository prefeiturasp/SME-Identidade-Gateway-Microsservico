"""Testes das regras de consulta sem dependência de SDK ou framework web."""

from unittest.mock import MagicMock

import pytest

from apps.provedores.contratos import ProvedorIdentidade
from apps.provedores.excecoes import ConsultaUsuariosIndisponivelError
from apps.provedores.services.consulta_usuario import (
    UsuarioNaoEncontradoError,
    existe_email_em_outro_usuario,
)


@pytest.fixture
def usuarios() -> MagicMock:
    """Simula as consultas usando o contrato unificado do provedor."""
    provedor = MagicMock(spec=ProvedorIdentidade)
    provedor.obter_id_por_login.return_value = "conta-atual"
    provedor.listar_ids_por_email.return_value = iter([])
    return provedor


@pytest.mark.parametrize(
    ("ids", "esperado"),
    [
        ([], False),
        (["conta-atual"], False),
        (["outra-conta"], True),
        (["conta-atual", "outra-conta"], True),
        (["outra-conta", "conta-atual"], True),
    ],
)
def test_exclui_a_conta_pelo_id(
    usuarios: MagicMock, ids: list[str], esperado: bool
) -> None:
    """Exclui a própria conta mesmo quando o ID é diferente do login."""
    usuarios.listar_ids_por_email.return_value = iter(ids)

    resultado = existe_email_em_outro_usuario(
        "1234567", "teste@example.com", usuarios
    )

    assert resultado is esperado


def test_login_inexistente_interrompe_antes_da_consulta_de_email(
    usuarios: MagicMock,
) -> None:
    """Não consulta duplicidade sem identificar a conta a excluir."""
    usuarios.obter_id_por_login.return_value = None

    with pytest.raises(UsuarioNaoEncontradoError):
        existe_email_em_outro_usuario(
            "inexistente", "teste@example.com", usuarios
        )
    usuarios.listar_ids_por_email.assert_not_called()


@pytest.mark.parametrize("etapa", ["login", "email"])
def test_falha_do_provedor_nao_vira_email_disponivel(
    usuarios: MagicMock, etapa: str
) -> None:
    """Uma consulta incompleta preserva a indisponibilidade."""
    if etapa == "login":
        usuarios.obter_id_por_login.side_effect = (
            ConsultaUsuariosIndisponivelError
        )
    else:
        usuarios.listar_ids_por_email.side_effect = (
            ConsultaUsuariosIndisponivelError
        )

    with pytest.raises(ConsultaUsuariosIndisponivelError):
        existe_email_em_outro_usuario("1234567", "teste@example.com", usuarios)
