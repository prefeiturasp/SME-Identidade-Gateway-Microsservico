"""Verifica a tradução entre a API do Keycloak e o contrato de identidade."""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from django.test import override_settings
from keycloak.exceptions import (
    KeycloakConnectionError,
    KeycloakGetError,
    KeycloakPostError,
    KeycloakPutError,
)

from apps.provedores.contratos import UsuarioIdentidadeCompatibilidade
from apps.provedores.excecoes import (
    AlteracaoNomeRejeitadaError,
    AlteracaoSenhaRejeitadaError,
    ContaNaoEncontradaError,
    PoliticaSenhaIncompativelError,
    ProvedorIndisponivelError,
    SenhaForaPoliticaError,
    SenhaNoHistoricoError,
)
from apps.provedores.fabrica import obter_provedor_identidade
from apps.provedores.keycloak import ProvedorKeycloak

_ID_CORESSO = "ff5c4b7d-a42a-4ec5-a100-6aa5e60be3ca"


@pytest.fixture
def admin() -> Iterator[MagicMock]:
    """Isola a fronteira de rede do adaptador."""
    with patch("keycloak.KeycloakAdmin") as obter:
        yield obter.return_value


def test_alteracao_nao_habilita_repeticao_de_transporte() -> None:
    """Não repete uma escrita cuja resposta pode ter sido perdida."""
    with patch("keycloak.KeycloakAdmin") as obter:
        ProvedorKeycloak().alterar_senha("conta-1", "NovaSenha123")
    obter.assert_called_once()
    assert obter.call_args.kwargs["max_retries"] == 0


def test_conta_normalizada_sem_campos_do_sdk(admin: MagicMock) -> None:
    """Expõe dados de domínio e mantém a consulta exata pelo login."""
    admin.get_users.return_value = [
        {
            "id": "conta-1",
            "username": "LOGIN",
            "firstName": "Maria",
            "lastName": "Silva",
            "email": "maria@example.com",
            "enabled": True,
            "attributes": {"rf": ["1234567"], "cpf": "12345678901"},
        }
    ]
    conta = ProvedorKeycloak().buscar_usuario_por_login("login")
    assert conta is not None
    assert (conta.id, conta.login, conta.nome, conta.ativo) == (
        "conta-1",
        "LOGIN",
        "Maria Silva",
        True,
    )
    assert conta.email == "maria@example.com"
    assert conta.rf == "1234567"
    assert conta.cpf == "12345678901"
    admin.get_users.assert_called_once_with(
        query={"username": "login", "exact": True}
    )


@pytest.mark.parametrize(
    ("atributo", "id_coresso"),
    [
        ([_ID_CORESSO], _ID_CORESSO),
        (_ID_CORESSO, _ID_CORESSO),
        ([], None),
    ],
)
def test_normaliza_id_coresso(
    admin: MagicMock, atributo: list[str] | str, id_coresso: str | None
) -> None:
    """Lê o identificador do CoreSSO sem substituir o ID do provedor."""
    admin.get_users.return_value = [
        {
            "id": "conta-1",
            "username": "LOGIN",
            "enabled": True,
            "attributes": {"id_coresso": atributo},
        }
    ]

    conta = ProvedorKeycloak().buscar_usuario_compatibilidade("login")

    assert isinstance(conta, UsuarioIdentidadeCompatibilidade)
    assert conta.id == "conta-1"
    assert conta.id_coresso == id_coresso
    assert conta.acoes_obrigatorias == ()
    assert not conta.precisa_atualizar_senha
    admin.get_users.assert_called_once_with(
        query={"username": "login", "exact": True}
    )


@pytest.mark.parametrize(
    ("ativo", "acoes", "esperado"),
    [
        (True, ["UPDATE_PASSWORD"], "troca_obrigatoria"),
        (False, ["UPDATE_PASSWORD"], "credencial_rejeitada"),
        (True, ["UPDATE_PASSWORD", "VERIFY_EMAIL"], "credencial_rejeitada"),
        (True, ["ACAO_CUSTOMIZADA"], "credencial_rejeitada"),
        (True, [], "credencial_rejeitada"),
    ],
)
def test_confirma_troca_obrigatoria_pelo_cadastro(
    admin: MagicMock, ativo: bool, acoes: list[str], esperado: str
) -> None:
    """Exige conta ativa com troca de senha como única ação pendente."""
    admin.get_users.return_value = [
        {
            "id": "conta-1",
            "username": "login",
            "enabled": ativo,
            "requiredActions": acoes,
        }
    ]
    provedor = ProvedorKeycloak()
    conta = provedor.buscar_usuario_compatibilidade("login")
    assert conta is not None
    assert conta.acoes_obrigatorias == tuple(acoes)
    assert conta.precisa_atualizar_senha == ("UPDATE_PASSWORD" in acoes)
    with patch("keycloak.KeycloakOpenID") as openid:
        openid.return_value.token.side_effect = KeycloakPostError(
            response_code=400,
            response_body=(
                b'{"error":"invalid_grant",'
                b'"error_description":"Account is not fully set up"}'
            ),
        )
        resultado = provedor.validar_credenciais(conta, "senha")

    assert resultado == esperado
    admin.get_users.assert_called_once_with(
        query={"username": "login", "exact": True}
    )
    admin.get_user.assert_not_called()


@pytest.mark.parametrize(
    ("status", "esperado"),
    [(404, ContaNaoEncontradaError), (503, ProvedorIndisponivelError)],
)
def test_falha_de_conta_tem_erro_neutro(
    admin: MagicMock, status: int, esperado: type[Exception]
) -> None:
    """Distingue ausência de conta de indisponibilidade do provedor."""
    admin.get_user.side_effect = KeycloakGetError(response_code=status)
    with pytest.raises(esperado):
        ProvedorKeycloak().obter_usuario("conta-1")


@pytest.mark.parametrize(
    ("status", "resposta", "esperado"),
    [
        (400, b"invalidPasswordHistoryMessage", SenhaNoHistoricoError),
        (400, b"invalidPasswordMinLengthMessage", SenhaForaPoliticaError),
        (400, b"outra rejeicao", AlteracaoSenhaRejeitadaError),
        (503, b"invalidPasswordHistoryMessage", ProvedorIndisponivelError),
    ],
)
def test_traduz_rejeicao_confirmada_da_senha(
    admin: MagicMock,
    status: int,
    resposta: bytes,
    esperado: type[Exception],
) -> None:
    """Só interpreta rejeições de senha quando o provedor confirma 400."""
    admin.set_user_password.side_effect = KeycloakPutError(
        response_code=status, response_body=resposta
    )
    with pytest.raises(esperado):
        ProvedorKeycloak().alterar_senha("conta-1", "NovaSenha123")


def test_timeout_nao_e_tratado_como_rejeicao(admin: MagicMock) -> None:
    """Resultado incerto permanece distinto de senha não aplicada."""
    admin.set_user_password.side_effect = KeycloakConnectionError("timeout")
    with pytest.raises(ProvedorIndisponivelError):
        ProvedorKeycloak().alterar_senha("conta-1", "NovaSenha123")


@pytest.mark.parametrize(
    ("nome", "primeiro_nome", "sobrenomes"),
    [
        ("  João\tPedro  da Silva  ", "João", "Pedro da Silva"),
        ("Madonna", "Madonna", ""),
    ],
)
def test_altera_nome_no_keycloak(
    admin: MagicMock, nome: str, primeiro_nome: str, sobrenomes: str
) -> None:
    """Envia apenas os campos de nome da conta ao Keycloak."""
    ProvedorKeycloak().alterar_nome("conta-1", nome)

    admin.update_user.assert_called_once_with(
        user_id="conta-1",
        payload={"firstName": primeiro_nome, "lastName": sobrenomes},
    )


def test_rejeita_nome_vazio_antes_da_atualizacao(admin: MagicMock) -> None:
    """Rejeita um nome sem caracteres antes de acessar o provedor."""
    with pytest.raises(AlteracaoNomeRejeitadaError):
        ProvedorKeycloak().alterar_nome("conta-1", " \t ")

    admin.update_user.assert_not_called()


@pytest.mark.parametrize(
    ("erro", "esperado"),
    [
        (KeycloakPutError(response_code=400), AlteracaoNomeRejeitadaError),
        (KeycloakPutError(response_code=503), ProvedorIndisponivelError),
        (KeycloakConnectionError("timeout"), ProvedorIndisponivelError),
    ],
)
def test_traduz_falhas_ao_alterar_nome(
    admin: MagicMock, erro: Exception, esperado: type[Exception]
) -> None:
    """Distingue recusa do nome de falhas técnicas."""
    admin.update_user.side_effect = erro

    with pytest.raises(esperado):
        ProvedorKeycloak().alterar_nome("conta-1", "João da Silva")


@pytest.mark.parametrize("politica", ["", "passwordHistory(4)"])
def test_politica_insuficiente_nao_prepara_conta(
    admin: MagicMock, politica: str
) -> None:
    """A aplicação exige cinco senhas sem depender da sintaxe do provedor."""
    admin.get_realm.return_value = {"passwordPolicy": politica}
    with pytest.raises(PoliticaSenhaIncompativelError):
        ProvedorKeycloak().preparar_alteracao_senha("conta-1", 5)
    admin.update_user.assert_not_called()


@override_settings(PROVEDOR_IDENTIDADE="adaptador_inexistente.Provedor")
def test_configuracao_invalida_nao_expoe_erro_de_importacao() -> None:
    """Uma configuração indisponível usa o erro neutro da aplicação."""
    with pytest.raises(ProvedorIndisponivelError):
        obter_provedor_identidade()


@pytest.mark.parametrize("ativo", [True, False])
@pytest.mark.parametrize(
    "id_coresso",
    [_ID_CORESSO, _ID_CORESSO.upper()],
)
def test_obtem_id_por_coresso(
    admin: MagicMock,
    ativo: bool,
    id_coresso: str,
) -> None:
    """Localiza a conta pelo identificador original, inclusive inativa."""
    admin.get_users.return_value = [
        {
            "id": "conta-1",
            "enabled": ativo,
            "attributes": {
                "id_coresso": [id_coresso],
            },
        }
    ]

    resultado = ProvedorKeycloak().obter_id_por_coresso(
        UUID(_ID_CORESSO)
    )

    assert resultado == "conta-1"

    admin.get_users.assert_called_once_with(
        query={
            "q": f"id_coresso:{_ID_CORESSO}",
            "exact": True,
            "max": 2,
        }
    )


@pytest.mark.parametrize(
    "usuarios",
    [
        [],
        [
            {
                "id": "conta-1",
                "attributes": {
                    "id_coresso": [
                        "aaaaaaaa-0000-0000-0000-000000000001",
                    ],
                },
            }
        ],
    ],
)
def test_id_coresso_nao_encontrado(
    admin: MagicMock,
    usuarios: list[dict],
) -> None:
    """Retorna None quando não houver uma conta correspondente."""
    admin.get_users.return_value = usuarios

    assert (
        ProvedorKeycloak().obter_id_por_coresso(UUID(_ID_CORESSO))
        is None
    )


@pytest.mark.parametrize(
    "usuarios",
    [
        {},
        ["usuario-invalido"],
        [
            {
                "id": "",
                "attributes": {"id_coresso": [_ID_CORESSO]},
            }
        ],
        [
            {
                "id": "conta-1",
                "attributes": {"id_coresso": [_ID_CORESSO]},
            },
            {
                "id": "conta-2",
                "attributes": {"id_coresso": [_ID_CORESSO]},
            },
        ],
    ],
)
def test_id_coresso_com_resposta_invalida_ou_ambigua(
    admin: MagicMock,
    usuarios: object,
) -> None:
    """Interrope a resolução de contas inválidas ou ambíguas."""
    admin.get_users.return_value = usuarios

    with pytest.raises(ProvedorIndisponivelError):
        ProvedorKeycloak().obter_id_por_coresso(UUID(_ID_CORESSO))


def test_falha_na_consulta_por_id_coresso(
    admin: MagicMock,
) -> None:
    """Traduz uma falha técnica durante a consulta da conta."""
    admin.get_users.side_effect = KeycloakGetError(
        response_code=503,
    )

    with pytest.raises(ProvedorIndisponivelError):
        ProvedorKeycloak().obter_id_por_coresso(UUID(_ID_CORESSO))
