"""Testes das regras de consulta sem dependência de SDK ou framework web."""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest

from apps.eol_autenticacao.services.consulta_usuario import (
    UsuarioNaoEncontradoError,
    consultar_dados_usuario,
    existe_email_em_outro_usuario,
)
from apps.provedores.contratos import ProvedorIdentidade
from apps.provedores.excecoes import (
    ConsultaUsuariosIndisponivelError,
    ProvedorIndisponivelError,
)


@pytest.fixture
def usuarios() -> Iterator[MagicMock]:
    """Simula as consultas usando o contrato unificado do provedor."""
    provedor = MagicMock(spec=ProvedorIdentidade)
    provedor.obter_id_por_login.return_value = "conta-atual"
    provedor.listar_ids_por_email.return_value = iter([])
    with patch(
        "apps.eol_autenticacao.services.consulta_usuario.obter_provedor_identidade",
        return_value=provedor,
    ):
        yield provedor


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
        "1234567", "teste@example.com"
    )

    assert resultado is esperado


def test_login_inexistente_interrompe_antes_da_consulta_de_email(
    usuarios: MagicMock,
) -> None:
    """Não consulta duplicidade sem identificar a conta a excluir."""
    usuarios.obter_id_por_login.return_value = None

    with pytest.raises(UsuarioNaoEncontradoError):
        existe_email_em_outro_usuario(
            "inexistente", "teste@example.com"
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
        existe_email_em_outro_usuario("1234567", "teste@example.com")


@pytest.mark.parametrize("operacao", ["email", "dados"])
@patch("apps.eol_autenticacao.services.consulta_usuario.obter_provedor_identidade")
def test_falha_de_inicializacao_e_traduzida_pelo_servico(
    obter_provedor: MagicMock, operacao: str
) -> None:
    """Mantém a indisponibilidade sem expor detalhes da configuração."""
    erro = ProvedorIndisponivelError("detalhe interno")
    obter_provedor.side_effect = erro

    with pytest.raises(
        ConsultaUsuariosIndisponivelError,
        match="^Provedor de identidade indisponível\\.$",
    ) as falha:
        if operacao == "email":
            existe_email_em_outro_usuario("1234567", "teste@example.com")
        else:
            consultar_dados_usuario("1234567")

    obter_provedor.assert_called_once_with()
    assert falha.value.__cause__ is erro


@patch("apps.eol_autenticacao.services.consulta_usuario.obter_provedor_identidade")
def test_inicializa_provedor_em_cada_consulta(
    obter_provedor: MagicMock,
) -> None:
    """Usa uma instância por consulta e reaproveita-a nas etapas de e-mail."""
    primeiro = MagicMock(spec=ProvedorIdentidade)
    primeiro.obter_id_por_login.return_value = "conta-atual"
    primeiro.listar_ids_por_email.return_value = ["conta-atual"]
    segundo = MagicMock(spec=ProvedorIdentidade)
    segundo.consultar_dados_usuario.return_value = {"username": "outro"}
    obter_provedor.side_effect = [primeiro, segundo]

    assert (
        existe_email_em_outro_usuario("1234567", "teste@example.com") is False
    )
    assert consultar_dados_usuario("outro") == {"username": "outro"}

    assert obter_provedor.call_count == 2
    primeiro.obter_id_por_login.assert_called_once_with("1234567")
    primeiro.listar_ids_por_email.assert_called_once_with("teste@example.com")
    segundo.consultar_dados_usuario.assert_called_once_with("outro")
