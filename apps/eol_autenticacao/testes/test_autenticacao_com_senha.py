"""Testes do fluxo de autenticação com senha pela rota do Gateway."""

import json
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, call, patch
from uuid import UUID

import httpx
import pytest
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from keycloak.exceptions import (
    KeycloakAuthenticationError,
    KeycloakGetError,
    KeycloakPostError,
)
from rest_framework.test import APIClient

if TYPE_CHECKING:
    from rest_framework.response import _MonkeyPatchedResponse

_ID_KEYCLOAK = "338651b8-fc20-46f2-99e0-cffba99efa91"
_ID_CORESSO = "ff5c4b7d-a42a-4ec5-a100-6aa5e60be3ca"
_RF = "1234567"
_CPF = "01234567890"
_NOME = "Maria Silva"
_SENHA = "senha-de-teste"
_FORMATO_SENHA_INICIAL = "Teste-{sufixo_login}"
_SENHA_INICIAL = "Teste-4567"
_USUARIO_EOL = "/api/v1/professores/servidores/buscar-usuario-eol/"
_CONTRATOS_ATIVOS = f"/api/v1/funcionarios/{_CPF}/contratos-externos-ativos/"
_PERFIS = f"/identidade-token/api/v1/perfis/{_ID_KEYCLOAK}/"
_JSON_LEGADO = "application/json-patch+json"
_FALHA_TECNICA = (
    "Houve um comportamento inesperado do sistema. Por favor, contate a SME."
)
_CREDENCIAIS_INVALIDAS = "Usuário ou senha incorretos."
_USUARIO_AUSENTE = "Usuário não encontrado."
_DADOS_EOL = {
    "CodigoRf": _RF,
    "Cpf": _CPF,
    "Nome": "  Maria   de Souza  ",
    "FuncoesExternas": [],
}
_FUNCOES_EXTERNAS_ESPERADAS = [12, 21]
_GRUPOS_FUNCOES_EXTERNAS = [
    {"id": 1, "grupo": 1, "funcao_externa_codigo": 21},
    {"id": 2, "grupo": 3, "funcao_externa_codigo": 12},
    {"id": 3, "grupo": 4, "funcao_externa_codigo": 21},
]
_GRUPOS = "https://token.test/api/v1/autorizacao-sgp/grupos-funcoes-externas/"


@pytest.fixture
def integracoes(settings: Any) -> Iterator[MagicMock]:
    """Mantém o provedor e os adaptadores reais, simulando as chamadas."""
    settings.API_KEY = "teste"
    settings.API_KEY_HEADER = "X-API-Key"
    settings.PROVEDOR_IDENTIDADE = "apps.provedores.keycloak.ProvedorKeycloak"
    settings.TOKEN_MS_URL = "https://token.test"
    settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO = _FORMATO_SENHA_INICIAL

    dependencias = MagicMock()
    dependencias.obter_admin.return_value = dependencias.admin
    dependencias.obter_openid.return_value = dependencias.openid
    dependencias.admin.get_users.return_value = [_conta(_RF)]
    dependencias.openid.token.return_value = {"access_token": "token-teste"}
    dependencias.professores.get.return_value = httpx.Response(204)
    dependencias.token.get.return_value = httpx.Response(
        200, json={"perfis": []}
    )
    clientes = {
        "professores": dependencias.professores,
        "token": dependencias.token,
    }
    with (
        patch("keycloak.KeycloakAdmin", new=dependencias.obter_admin),
        patch("keycloak.KeycloakOpenID", new=dependencias.obter_openid),
        patch(
            "apps.eol_autenticacao.services.clientes.get_api_client",
            side_effect=clientes.__getitem__,
        ),
    ):
        yield dependencias


def _conta(login: str, *, ativo: bool = True) -> dict[str, Any]:
    """Cria um cadastro com identificadores distintos em cada sistema."""
    return {
        "id": _ID_KEYCLOAK,
        "username": login,
        "firstName": "Maria",
        "lastName": "Silva",
        "enabled": ativo,
        "attributes": {"id_coresso": [_ID_CORESSO], "rf": [_RF]},
    }


def _requisitar(
    corpo: dict[str, str] | str | None = None,
    *,
    chave: str = "teste",
    tipo: str = "application/json",
) -> "_MonkeyPatchedResponse":
    """Envia o corpo do cenário à rota pública do Gateway."""
    if corpo is None:
        corpo = {"login": _RF, "senha": _SENHA}
    if isinstance(corpo, dict):
        corpo = json.dumps(corpo)
    cliente = APIClient()
    if chave:
        cliente.credentials(HTTP_X_API_KEY=chave)
    return cliente.post(
        reverse("eol_autenticacao:autenticar"),
        corpo,
        content_type=tipo,
    )


@pytest.mark.parametrize(
    ("corpo", "tipo"),
    [
        ({"Login": f" {_RF} ", "Senha": f" {_SENHA} "}, _JSON_LEGADO),
        (
            {
                "login": f" {_RF} ",
                "senha": f" {_SENHA} ",
                "Login": "ignorado",
                "Senha": "ignorada",
            },
            "application/json",
        ),
    ],
)
def test_autentica_e_sincroniza_nome(
    integracoes: MagicMock, corpo: dict[str, str], tipo: str
) -> None:
    """Valida a senha original antes da consulta e sincronização do nome."""
    integracoes.professores.get.return_value = httpx.Response(
        200, json=_DADOS_EOL
    )

    resposta = _requisitar(corpo, tipo=tipo)

    assert resposta.status_code == 200
    assert resposta.json() == {
        "usuarioId": _ID_CORESSO,
        "codigoRf": _RF,
        "nome": "Maria de Souza",
        "status": 0,
    }
    integracoes.admin.get_users.assert_called_once_with(
        query={"username": _RF, "exact": True}
    )
    integracoes.assert_has_calls(
        [
            call.openid.token(_RF, f" {_SENHA} "),
            call.professores.get(_USUARIO_EOL, params={"codigo_rf": _RF}),
            call.admin.update_user(
                user_id=_ID_KEYCLOAK,
                payload={"firstName": "Maria", "lastName": "de Souza"},
            ),
        ]
    )
    integracoes.token.get.assert_not_called()
    integracoes.admin.create_user.assert_not_called()


@pytest.mark.parametrize(
    ("login", "senha", "status"),
    [
        (_RF, _SENHA_INICIAL, 1),
        (_RF, f" {_SENHA_INICIAL} ", 0),
        ("abc", "Teste-0abc", 1),
    ],
)
def test_status_compara_senha_padrao_em_conta_sem_acoes(
    integracoes: MagicMock, login: str, senha: str, status: int
) -> None:
    """Usa o login normalizado no padrão e preserva a senha informada."""
    integracoes.admin.get_users.return_value = [_conta(login)]

    resposta = _requisitar({"login": f" {login} ", "senha": senha})

    assert resposta.status_code == 200
    assert resposta.json()["status"] == status
    integracoes.openid.token.assert_called_once_with(login, senha)


@pytest.mark.parametrize("formato", [None, "", "Teste-{rf}", "Teste-{"])
def test_conta_existente_exige_formato_da_senha_padrao(
    integracoes: MagicMock, settings: Any, formato: str | None
) -> None:
    """Retorna a falha técnica legada se o status não puder ser calculado."""
    settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO = formato

    resposta = _requisitar()

    assert resposta.status_code == 400
    assert resposta.json() == _FALHA_TECNICA
    integracoes.openid.token.assert_called_once_with(_RF, _SENHA)
    integracoes.admin.create_user.assert_not_called()


@pytest.mark.parametrize("chave", ["", "incorreta"])
def test_exige_api_key(integracoes: MagicMock, chave: str) -> None:
    """Rejeita a requisição antes de instanciar o cliente do Keycloak."""
    resposta = _requisitar(chave=chave)

    assert resposta.status_code == 401
    assert "detail" in resposta.json()
    integracoes.obter_admin.assert_not_called()


@pytest.mark.parametrize(
    ("corpo", "campo"),
    [
        ({"senha": _SENHA}, "login"),
        ({"login": "   ", "senha": _SENHA}, "login"),
        ({"login": "1" * 21, "senha": _SENHA}, "login"),
        ({"login": _RF}, "senha"),
        ({"login": _RF, "senha": ""}, "senha"),
        ({"login": _RF, "senha": "x" * 101}, "senha"),
    ],
)
def test_rejeita_entrada_invalida(
    integracoes: MagicMock, corpo: dict[str, str], campo: str
) -> None:
    """Retorna o erro do campo antes de consultar a conta."""
    resposta = _requisitar(corpo)

    assert resposta.status_code == 400
    assert campo in resposta.json()
    integracoes.obter_admin.assert_not_called()


@pytest.mark.parametrize(
    ("corpo", "tipo", "status", "campo"),
    [
        ("{", "application/json", 400, "detail"),
        ("[]", "application/json", 400, "non_field_errors"),
        ("login=1234567", "application/x-www-form-urlencoded", 415, "detail"),
    ],
)
def test_rejeita_corpo_ou_tipo_invalidos(
    integracoes: MagicMock, corpo: str, tipo: str, status: int, campo: str
) -> None:
    """Rejeita erros de leitura e de estrutura antes de consultar a conta."""
    resposta = _requisitar(corpo, tipo=tipo)

    assert resposta.status_code == status
    assert campo in resposta.json()
    integracoes.obter_admin.assert_not_called()


def test_conta_interna_desabilitada_retorna_situacao_legada(
    integracoes: MagicMock,
) -> None:
    """Devolve a situação 4 sem chamar a validação de senha."""
    integracoes.admin.get_users.return_value = [_conta(_RF, ativo=False)]

    resposta = _requisitar()

    assert resposta.status_code == 200
    assert resposta.json() == {
        "usuarioId": str(UUID(int=0)),
        "codigoRf": None,
        "nome": None,
        "status": 4,
    }
    integracoes.obter_openid.assert_not_called()
    integracoes.professores.get.assert_not_called()


@pytest.mark.parametrize("existe", [False, True])
def test_conta_externa_ausente_ou_desabilitada(
    integracoes: MagicMock, existe: bool
) -> None:
    """Impede a autenticação e o provisionamento do candidato externo."""
    integracoes.admin.get_users.return_value = (
        [_conta(_CPF, ativo=False)] if existe else []
    )

    resposta = _requisitar({"login": _CPF, "senha": _SENHA})

    assert resposta.status_code == 401
    assert resposta.json() == _USUARIO_AUSENTE
    integracoes.obter_openid.assert_not_called()
    integracoes.professores.get.assert_not_called()
    integracoes.token.get.assert_not_called()
    integracoes.admin.create_user.assert_not_called()


@pytest.mark.parametrize(
    ("erro", "status", "mensagem"),
    [
        (TimeoutError(), 400, _FALHA_TECNICA),
        (KeycloakPostError(response_code=503), 400, _FALHA_TECNICA),
        (TypeError("formato inesperado do token"), 400, _FALHA_TECNICA),
        (RuntimeError("falha inesperada"), 400, _FALHA_TECNICA),
        (
            KeycloakAuthenticationError(
                response_code=401, response_body=b'{"error":"invalid_client"}'
            ),
            400,
            _FALHA_TECNICA,
        ),
        (
            KeycloakAuthenticationError(
                response_code=401, response_body=b'{"error":"invalid_grant"}'
            ),
            401,
            _CREDENCIAIS_INVALIDAS,
        ),
    ],
)
def test_resposta_a_falhas_na_validacao_da_senha(
    integracoes: MagicMock, erro: Exception, status: int, mensagem: str
) -> None:
    """Distingue a rejeição de credenciais de falhas técnicas no POST."""
    integracoes.admin.get_users.return_value = [
        {**_conta(_CPF), "requiredActions": ["UPDATE_PASSWORD"]}
    ]
    integracoes.openid.token.side_effect = erro

    resposta = _requisitar({"login": _CPF, "senha": _SENHA})

    assert resposta.status_code == status
    assert resposta.json() == mensagem
    integracoes.openid.token.assert_called_once_with(_CPF, _SENHA)
    integracoes.admin.get_user.assert_not_called()
    integracoes.admin.update_user.assert_not_called()
    integracoes.professores.get.assert_not_called()
    integracoes.token.get.assert_not_called()


@pytest.mark.parametrize(
    ("acoes", "senha", "status_http", "status_autenticacao"),
    [
        (["UPDATE_PASSWORD"], _SENHA, 200, 0),
        (["UPDATE_PASSWORD"], _SENHA_INICIAL, 200, 1),
        (["UPDATE_PASSWORD", "VERIFY_EMAIL"], _SENHA_INICIAL, 401, None),
    ],
)
def test_autenticacao_de_conta_com_acoes_pendentes(
    integracoes: MagicMock,
    acoes: list[str],
    senha: str,
    status_http: int,
    status_autenticacao: int | None,
) -> None:
    """Valida a conta com ações pendentes e calcula o status pela senha."""
    integracoes.admin.get_users.return_value = [
        {**_conta(_RF), "requiredActions": acoes}
    ]
    integracoes.openid.token.side_effect = KeycloakPostError(
        response_code=400,
        response_body=(
            b'{"error":"invalid_grant",'
            b'"error_description":"Account is not fully set up"}'
        ),
    )

    resposta = _requisitar({"login": _RF, "senha": senha})

    assert resposta.status_code == status_http
    if status_autenticacao is not None:
        assert resposta.json() == {
            "usuarioId": _ID_CORESSO,
            "codigoRf": _RF,
            "nome": _NOME,
            "status": status_autenticacao,
        }
        integracoes.professores.get.assert_called_once_with(
            _USUARIO_EOL, params={"codigo_rf": _RF}
        )
        integracoes.admin.update_user.assert_not_called()
    else:
        assert resposta.json() == _CREDENCIAIS_INVALIDAS
        integracoes.professores.get.assert_not_called()
    integracoes.openid.token.assert_called_once_with(_RF, senha)
    integracoes.admin.get_users.assert_called_once_with(
        query={"username": _RF, "exact": True}
    )
    integracoes.admin.get_user.assert_not_called()


@pytest.mark.parametrize(
    ("perfis", "funcoes_eol", "contratos", "status"),
    [
        ([{"sistema_id": 1000}], [], None, 200),
        ([], [], [{"cpf": _CPF, "funcao": 12}], 200),
        ([], [{"Codigo": 42}], [{"cpf": _CPF, "funcao": 21}], 200),
        ([], [{"Codigo": 42}], [], 401),
        ([], [], [{"cpf": _CPF, "funcao": 7}], 400),
    ],
)
def test_autentica_externo_com_perfil_ou_contrato_ativo(
    integracoes: MagicMock,
    perfis: list[dict[str, int]],
    funcoes_eol: list[dict[str, int]],
    contratos: list[dict[str, str | int]] | None,
    status: int,
) -> None:
    """Consulta o perfil pelo ID nativo e recorre ao contrato pelo CPF."""
    integracoes.admin.get_users.return_value = [_conta(_CPF)]
    integracoes.token.get.side_effect = [
        httpx.Response(200, json={"perfis": perfis}),
        httpx.Response(200, json=_GRUPOS_FUNCOES_EXTERNAS),
    ]

    respostas = [
        httpx.Response(
            200,
            json={
                **_DADOS_EOL,
                "Nome": _NOME,
                "FuncoesExternas": funcoes_eol,
            },
        )
    ]
    if contratos is not None:
        respostas.append(httpx.Response(200, json=contratos))
    integracoes.professores.get.side_effect = respostas

    resposta = _requisitar({"login": _CPF, "senha": _SENHA})

    assert resposta.status_code == status
    if status == 200:
        assert resposta.json() == {
            "usuarioId": _ID_CORESSO,
            "codigoRf": _RF,
            "nome": _NOME,
            "status": 0,
        }
    elif status == 400:
        assert resposta.json() == _FALHA_TECNICA
    else:
        assert resposta.json() == _USUARIO_AUSENTE
    chamadas = [
        call.openid.token(_CPF, _SENHA),
        call.professores.get(_USUARIO_EOL, params={"cpf": _CPF}),
        call.token.get(_PERFIS, params={"sistema_id": 1000}),
    ]
    if contratos is not None:
        chamadas.append(call.token.get(_GRUPOS, params={}))
        chamadas.append(
            call.professores.get(
                _CONTRATOS_ATIVOS,
                params={"cd_funcao_externa": _FUNCOES_EXTERNAS_ESPERADAS},
            )
        )
    integracoes.assert_has_calls(chamadas)

    assert integracoes.token.get.call_count == (1 if contratos is None else 2)
    assert integracoes.professores.get.call_count == (
        1 if contratos is None else 2
    )


@pytest.mark.parametrize("servico", ["professores", "token"])
def test_timeout_dos_microsservicos_retorna_erro_legado(
    integracoes: MagicMock, servico: str
) -> None:
    """Traduz o timeout posterior à validação da senha para HTTP 400."""
    integracoes.admin.get_users.return_value = [_conta(_CPF)]
    consulta = getattr(integracoes, servico).get
    consulta.side_effect = httpx.ReadTimeout("detalhe interno")

    resposta = _requisitar({"login": _CPF, "senha": _SENHA})

    assert resposta.status_code == 400
    assert resposta.json() == _FALHA_TECNICA
    consulta.assert_called_once()


def test_primeiro_acesso_cria_conta_com_senha_definitiva(
    integracoes: MagicMock,
) -> None:
    """Provisiona o cadastro confirmado e relê o UUID antes de responder."""
    admin = integracoes.admin
    admin.get_users.return_value = []
    admin.create_user.return_value = _ID_KEYCLOAK
    admin.get_user.side_effect = lambda usuario_id: {
        **admin.create_user.call_args.args[0],
        "id": usuario_id,
    }
    integracoes.professores.get.return_value = httpx.Response(
        200, json=_DADOS_EOL
    )

    resposta = _requisitar({"login": _RF, "senha": _SENHA_INICIAL})

    assert resposta.status_code == 200
    cadastro = admin.create_user.call_args.args[0]
    id_coresso = cadastro["attributes"]["id_coresso"][0]
    assert UUID(id_coresso).int != 0
    assert resposta.json() == {
        "usuarioId": id_coresso,
        "codigoRf": _RF,
        "nome": "Maria de Souza",
        "status": 1,
    }
    integracoes.assert_has_calls(
        [
            call.admin.get_users(query={"username": _RF, "exact": True}),
            call.professores.get(_USUARIO_EOL, params={"codigo_rf": _RF}),
            call.admin.create_user(
                {
                    "username": _RF,
                    "enabled": True,
                    "firstName": "Maria",
                    "lastName": "de Souza",
                    "credentials": [
                        {
                            "type": "password",
                            "value": _SENHA_INICIAL,
                            "temporary": False,
                        }
                    ],
                    "attributes": {
                        "cpf": [_CPF],
                        "rf": [_RF],
                        "fonte": ["eol"],
                        "id_coresso": [id_coresso],
                    },
                }
            ),
            call.admin.get_user(_ID_KEYCLOAK),
        ]
    )
    admin.get_user.assert_called_once()
    integracoes.professores.get.assert_called_once()
    integracoes.obter_openid.assert_not_called()
    integracoes.token.get.assert_not_called()

    admin.get_users.return_value = [{**cadastro, "id": _ID_KEYCLOAK}]
    integracoes.professores.get.return_value = httpx.Response(204)

    novo_login = _requisitar({"login": _RF, "senha": _SENHA_INICIAL})

    assert novo_login.status_code == 200
    assert novo_login.json() == resposta.json()
    integracoes.openid.token.assert_called_once_with(_RF, _SENHA_INICIAL)
    admin.create_user.assert_called_once()


@pytest.mark.parametrize(
    ("cadastro", "status", "mensagem"),
    [
        (httpx.Response(204), 401, _CREDENCIAIS_INVALIDAS),
        (
            httpx.Response(200, json={**_DADOS_EOL, "CodigoRf": "9999999"}),
            400,
            _FALHA_TECNICA,
        ),
        (
            httpx.Response(200, json={**_DADOS_EOL, "Nome": None}),
            400,
            _FALHA_TECNICA,
        ),
        (
            httpx.Response(200, json={**_DADOS_EOL, "Cpf": None}),
            400,
            _FALHA_TECNICA,
        ),
    ],
)
def test_primeiro_acesso_exige_cadastro_eol(
    integracoes: MagicMock,
    cadastro: httpx.Response,
    status: int,
    mensagem: str,
) -> None:
    """Recusa o login sem cadastro íntegro para provisionamento."""
    integracoes.admin.get_users.return_value = []
    integracoes.professores.get.return_value = cadastro

    resposta = _requisitar({"login": _RF, "senha": _SENHA_INICIAL})

    assert resposta.status_code == status
    assert resposta.json() == mensagem
    integracoes.professores.get.assert_called_once_with(
        _USUARIO_EOL, params={"codigo_rf": _RF}
    )
    integracoes.admin.create_user.assert_not_called()
    integracoes.obter_openid.assert_not_called()


@pytest.mark.parametrize(
    ("formato", "senha", "status", "mensagem"),
    [
        (_FORMATO_SENHA_INICIAL, _SENHA, 401, _CREDENCIAIS_INVALIDAS),
        (None, _SENHA_INICIAL, 400, _FALHA_TECNICA),
        ("Teste-{rf}", _SENHA_INICIAL, 400, _FALHA_TECNICA),
    ],
)
def test_primeiro_acesso_exige_senha_inicial_valida(
    integracoes: MagicMock,
    settings: Any,
    formato: str | None,
    senha: str,
    status: int,
    mensagem: str,
) -> None:
    """Impede a criação se a senha divergir ou o formato for inválido."""
    settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO = formato
    integracoes.admin.get_users.return_value = []
    integracoes.professores.get.return_value = httpx.Response(
        200, json=_DADOS_EOL
    )

    resposta = _requisitar({"login": _RF, "senha": senha})

    assert resposta.status_code == status
    assert resposta.json() == mensagem
    integracoes.admin.create_user.assert_not_called()
    integracoes.obter_openid.assert_not_called()


@pytest.mark.parametrize(
    ("situacao", "status"),
    [("valida", 200), ("rejeitada", 401), ("conta_ausente", 400)],
)
def test_conflito_de_criacao_exige_validar_senha_da_conta_existente(
    integracoes: MagicMock, situacao: str, status: int
) -> None:
    """Reconsulta a conta após 409 para confirmar o cadastro e a senha."""
    admin = integracoes.admin
    conta_existente = [] if situacao == "conta_ausente" else [_conta(_RF)]
    admin.get_users.side_effect = [[], conta_existente]
    admin.create_user.side_effect = KeycloakPostError(response_code=409)
    if situacao == "rejeitada":
        integracoes.openid.token.side_effect = KeycloakPostError(
            response_code=400, response_body=b'{"error":"invalid_grant"}'
        )
    integracoes.professores.get.return_value = httpx.Response(
        200, json=_DADOS_EOL
    )

    resposta = _requisitar({"login": _RF, "senha": _SENHA_INICIAL})

    assert resposta.status_code == status
    admin.create_user.assert_called_once()
    assert admin.get_users.call_args_list == [
        call(query={"username": _RF, "exact": True}),
        call(query={"username": _RF, "exact": True}),
    ]
    integracoes.professores.get.assert_called_once_with(
        _USUARIO_EOL, params={"codigo_rf": _RF}
    )
    if conta_existente:
        integracoes.openid.token.assert_called_once_with(_RF, _SENHA_INICIAL)
    else:
        integracoes.obter_openid.assert_not_called()
    if status == 200:
        assert resposta.json() == {
            "usuarioId": _ID_CORESSO,
            "codigoRf": _RF,
            "nome": "Maria de Souza",
            "status": 1,
        }
    else:
        assert resposta.json() == (
            _CREDENCIAIS_INVALIDAS if status == 401 else _FALHA_TECNICA
        )


def test_schema_documenta_api_key_formatos_e_respostas() -> None:
    """Expõe o mesmo contrato de resposta nas duas rotas de autenticação."""
    schema = SchemaGenerator().get_schema(request=None, public=True)
    operacao = schema["paths"][
        "/identidade-gateway/api/v1/eol-autenticacao/Autenticar/"
    ]["post"]

    assert operacao["security"] == [{"ApiKeyAuth": []}]
    assert set(operacao["requestBody"]["content"]) == {
        "application/json",
        _JSON_LEGADO,
    }
    assert set(operacao["responses"]) == {"200", "400", "401"}
    sem_senha = schema["paths"][
        "/identidade-gateway/api/v1/eol-autenticacao/AutenticarSemSenha/{login}"
    ]["get"]
    assert sem_senha["responses"] == operacao["responses"]


@pytest.mark.parametrize(
    ("retorno", "status_esperado", "mensagem"),
    [
        (
            httpx.Response(200, json=[]),
            400,
            "Nenhuma função externa foi vinculada.",
        ),
        (httpx.Response(200, json={}), 400, _FALHA_TECNICA),
        (httpx.Response(200, json=[{}]), 400, _FALHA_TECNICA),
        (
            httpx.Response(200, json=[{"funcao_externa_codigo": True}]),
            400,
            _FALHA_TECNICA,
        ),
        (httpx.Response(200, text="inválido"), 400, _FALHA_TECNICA),
        (httpx.Response(200, json=[None]), 400, _FALHA_TECNICA),
        (
            httpx.Response(200, json=[{"funcao_externa_codigo": "12"}]),
            400,
            _FALHA_TECNICA,
        ),
        (httpx.Response(503), 400, _FALHA_TECNICA),
        (httpx.ConnectError("interno"), 400, _FALHA_TECNICA),
        (httpx.ReadTimeout("interno"), 400, _FALHA_TECNICA),
    ],
)
def test_funcoes_externas_vazias_ou_com_falha(
    integracoes: MagicMock,
    retorno: httpx.Response | Exception,
    status_esperado: int,
    mensagem: str,
) -> None:
    """Não consulta contratos sem uma lista válida de funções externas.

    Args:
        integracoes: Mocks do provedor de identidade e dos microsserviços.
        retorno: Resposta ou exceção simulada na consulta das funções.
        status_esperado: Código HTTP esperado para o cenário.
        mensagem: Mensagem de erro esperada no corpo da resposta.
    """
    integracoes.admin.get_users.return_value = [_conta(_CPF)]

    integracoes.token.get.side_effect = [
        httpx.Response(200, json={"perfis": []}),
        retorno,
    ]

    resposta = _requisitar({"login": _CPF, "senha": _SENHA})

    assert resposta.status_code == status_esperado
    assert resposta.json() == mensagem

    assert integracoes.token.get.call_args_list == [
        call(_PERFIS, params={"sistema_id": 1000}),
        call(_GRUPOS, params={}),
    ]

    integracoes.professores.get.assert_called_once_with(
        _USUARIO_EOL, params={"cpf": _CPF}
    )


def test_timeout_keycloak_mantem_400_e_registra_causa(
    integracoes: MagicMock,
) -> None:
    """Preserva o contrato EOL e registra o 504 da consulta da conta."""
    integracoes.admin.get_users.side_effect = KeycloakGetError(
        "conteudo-privado", 504
    )
    with patch("apps.core.diagnostico.logger") as log:
        resposta = _requisitar()

    assert resposta.status_code == 400
    assert resposta.json() == _FALHA_TECNICA
    campos = log.error.call_args.kwargs
    assert campos["operacao"] == "autenticar_eol"
    assert campos["motivo"] == "timeout"
    assert campos["upstream_status_code"] == 504
    assert campos["causa"] == "KeycloakGetError"
    assert "conteudo-privado" not in str(log.mock_calls)
    assert _RF not in str(log.mock_calls)
    assert _SENHA not in str(log.mock_calls)
