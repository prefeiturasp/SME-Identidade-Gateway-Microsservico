"""Testes da autorização da Sondagem pela rota HTTP do Gateway."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock, patch
from uuid import UUID

import httpx
import jwt
import pytest
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APIClient

from apps.provedores.contratos import UsuarioIdentidadeCompatibilidade
from apps.provedores.excecoes import (
    ProvedorIndisponivelError,
    TempoLimiteProvedorError,
)

_ROTA = "eol_autenticacao_sondagem:autorizacao_sondagem"
_LOGIN = "maria.silva"
_PERFIL = UUID("aaaaaaaa-0000-0000-0000-000000000001")
_API_KEY = "chave-teste"
_EMISSOR = "emissor-teste"
_AUDIENCIA = "sondagem-teste"
_CHAVE_JWT = "chave-sintetica-para-assinar-tokens-de-teste"
_FALHA_TECNICA = (
    "Houve um comportamento inesperado do sistema. Por favor, contate a SME."
)
_CONTA = UsuarioIdentidadeCompatibilidade(
    id="338651b8-fc20-46f2-99e0-cffba99efa91",
    login=_LOGIN,
    nome="Maria Silva",
    email=None,
    ativo=True,
    rf="1234567",
)
_ACESSOS = [
    {
        "recurso": {
            "id": "recurso-10",
            "atributos": {"coresso_mod_id": ["10"]},
        },
        "acoes": ["consultar"],
    }
]
_TRADUCAO = "/api/v1/autorizacao-sgp/permissoes/sondagem/traduzir/"
_SERVICO = "apps.eol_autenticacao_sondagem.services.autorizacao"
_CLIENTE = "apps.eol_autenticacao_sondagem.services.clientes.get_api_client"


@pytest.fixture
def integracoes(
    settings: Any, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Mock]:
    """Configura a rota e simula os provedores e o cliente do MS-Token."""
    settings.API_KEY = _API_KEY
    settings.API_KEY_HEADER = "X-API-Key"
    settings.TOKEN_MS_URL = "https://token.test"
    monkeypatch.setenv("EOL_JWT_ISSUER", _EMISSOR)
    monkeypatch.setenv("EOL_JWT_AUDIENCE", _AUDIENCIA)
    monkeypatch.setenv("EOL_JWT_SIGNING_KEY", _CHAVE_JWT)

    dependencias = Mock()
    dependencias.identidade.buscar_usuario_compatibilidade.return_value = (
        _CONTA
    )
    dependencias.autorizacao.consultar.return_value = _ACESSOS
    dependencias.token.post.return_value = httpx.Response(200, json=[10, 12])

    with (
        patch(
            f"{_SERVICO}.obter_provedor_identidade",
            return_value=dependencias.identidade,
        ),
        patch(
            f"{_SERVICO}.obter_provedor_autorizacao",
            return_value=dependencias.autorizacao,
        ),
        patch(_CLIENTE, return_value=dependencias.token) as obter_cliente,
    ):
        dependencias.obter_cliente = obter_cliente
        yield dependencias


def _url(login: str = _LOGIN, perfil: str = str(_PERFIL)) -> str:
    """Monta a rota com o login e o perfil do cenário."""
    return str(reverse(_ROTA, kwargs={"login": login, "perfil": perfil}))


def _requisitar(
    login: str = _LOGIN, perfil: str = str(_PERFIL), chave: str = _API_KEY
) -> Response:
    """Consulta os dados de acesso pelo contrato HTTP da Sondagem."""
    cabecalhos = {"HTTP_X_API_KEY": chave} if chave else {}
    return APIClient().get(_url(login, perfil), **cabecalhos)


@pytest.mark.parametrize(
    ("permissoes", "roles"),
    [([], None), ([10], "10"), ([10, 12], ["10", "12"])],
    ids=["sem-permissoes", "uma-permissao", "varias-permissoes"],
)
def test_retorna_token_assinado_e_permissoes(
    integracoes: Mock, permissoes: list[int], roles: str | list[str] | None
) -> None:
    """Preserva os campos e as claims legadas da autorização."""
    integracoes.token.post.return_value = httpx.Response(200, json=permissoes)

    inicio = datetime.now(UTC)
    resposta = _requisitar()
    fim = datetime.now(UTC)

    assert resposta.status_code == status.HTTP_200_OK
    corpo = resposta.json()
    token = corpo["token"]
    claims = jwt.decode(
        token,
        _CHAVE_JWT,
        algorithms=["HS256"],
        audience=_AUDIENCIA,
        issuer=_EMISSOR,
    )
    assert int(inicio.timestamp()) <= claims["nbf"] <= int(fim.timestamp())
    esperadas: dict[str, object] = {
        "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name": _LOGIN,
        "login": _LOGIN,
        "nome": "Maria Silva",
        "rf": "1234567",
        "perfil": str(_PERFIL),
        "iss": _EMISSOR,
        "aud": _AUDIENCIA,
        "nbf": claims["nbf"],
        "exp": claims["nbf"] + 3 * 60 * 60,
    }
    if roles is not None:
        esperadas["roles"] = roles
    assert claims == esperadas

    expiracao = datetime.fromtimestamp(claims["exp"], UTC)
    assert corpo == {
        "token": token,
        "dataExpiracaoToken": expiracao.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "permissoes": permissoes,
    }
    integracoes.identidade.buscar_usuario_compatibilidade.assert_called_once_with(
        _LOGIN
    )
    integracoes.autorizacao.consultar.assert_called_once_with(_PERFIL)
    integracoes.obter_cliente.assert_called_once_with("token")
    integracoes.token.post.assert_called_once_with(
        f"/identidade-token{_TRADUCAO}", payload={"acessos": _ACESSOS}
    )


def test_traduz_acessos_quando_url_base_inclui_prefixo(
    settings: Any, integracoes: Mock
) -> None:
    """Usa o caminho relativo quando a URL do MS-Token já tem prefixo."""
    settings.TOKEN_MS_URL = "https://token.test/identidade-token/"

    resposta = _requisitar()

    assert resposta.status_code == status.HTTP_200_OK
    integracoes.token.post.assert_called_once_with(
        _TRADUCAO, payload={"acessos": _ACESSOS}
    )


@pytest.mark.parametrize("chave", ["", "incorreta"])
def test_exige_api_key(integracoes: Mock, chave: str) -> None:
    """Bloqueia a requisição antes da consulta de identidade."""
    resposta = _requisitar(chave=chave)

    assert resposta.status_code == status.HTTP_401_UNAUTHORIZED
    integracoes.identidade.buscar_usuario_compatibilidade.assert_not_called()


@pytest.mark.parametrize(
    ("login", "perfil", "campo"),
    [(" ", str(_PERFIL), "login"), (_LOGIN, "invalido", "perfil")],
)
def test_rejeita_parametros_invalidos(
    integracoes: Mock, login: str, perfil: str, campo: str
) -> None:
    """Indica o parâmetro inválido antes de consultar os provedores."""
    resposta = _requisitar(login=login, perfil=perfil)

    assert resposta.status_code == status.HTTP_400_BAD_REQUEST
    assert set(resposta.json()) == {campo}
    integracoes.identidade.buscar_usuario_compatibilidade.assert_not_called()


def test_post_retorna_metodo_nao_permitido(integracoes: Mock) -> None:
    """Recusa POST antes da consulta de identidade."""
    resposta = APIClient().post(_url(), HTTP_X_API_KEY=_API_KEY)

    assert resposta.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
    integracoes.identidade.buscar_usuario_compatibilidade.assert_not_called()


@pytest.mark.parametrize(
    "conta", [None, replace(_CONTA, ativo=False)], ids=["ausente", "inativa"]
)
def test_conta_ausente_ou_inativa(
    integracoes: Mock, conta: UsuarioIdentidadeCompatibilidade | None
) -> None:
    """Retorna a mensagem legada e encerra o fluxo antes das permissões."""
    integracoes.identidade.buscar_usuario_compatibilidade.return_value = conta

    resposta = _requisitar()

    assert resposta.status_code == status.HTTP_400_BAD_REQUEST
    assert resposta.json() == "Usuário não encontrado."
    integracoes.autorizacao.consultar.assert_not_called()
    integracoes.token.post.assert_not_called()


@pytest.mark.parametrize(
    "erro",
    [
        ProvedorIndisponivelError("interno"),
        TempoLimiteProvedorError("interno"),
        RuntimeError("interno"),
    ],
)
def test_falhas_na_consulta_do_perfil(
    integracoes: Mock, erro: Exception
) -> None:
    """Mantém a mensagem pública e interrompe a tradução das concessões."""
    integracoes.autorizacao.consultar.side_effect = erro

    resposta = _requisitar()

    assert resposta.status_code == status.HTTP_400_BAD_REQUEST
    assert resposta.json() == _FALHA_TECNICA
    integracoes.token.post.assert_not_called()


@pytest.mark.parametrize(
    "resultado",
    [
        httpx.ConnectError("interno"),
        httpx.ReadTimeout("interno"),
        httpx.Response(503, text="interno"),
        httpx.Response(200, text="interno"),
        httpx.Response(200, json={"permissoes": [10]}),
        httpx.Response(200, json=["10"]),
        httpx.Response(200, json=[True]),
    ],
    ids=["conexao", "timeout", "http", "json", "objeto", "texto", "booleano"],
)
def test_falhas_na_traducao_de_permissoes(
    integracoes: Mock, resultado: httpx.Response | Exception
) -> None:
    """Converte falhas do MS-Token na mensagem legada sem emitir o JWT."""
    if isinstance(resultado, Exception):
        integracoes.token.post.side_effect = resultado
    else:
        integracoes.token.post.return_value = resultado

    resposta = _requisitar()

    assert resposta.status_code == status.HTTP_400_BAD_REQUEST
    assert resposta.json() == _FALHA_TECNICA


def test_falha_de_configuracao_da_assinatura(
    integracoes: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Devolve a mensagem legada quando a chave de assinatura está ausente."""
    monkeypatch.delenv("EOL_JWT_SIGNING_KEY")

    resposta = _requisitar()

    assert resposta.status_code == status.HTTP_400_BAD_REQUEST
    assert resposta.json() == _FALHA_TECNICA
    integracoes.token.post.assert_called_once()


def test_schema_documenta_api_key_e_parametros_de_caminho() -> None:
    """Publica a rota legada e o formato UUID do perfil no OpenAPI."""
    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert schema is not None
    caminho = (
        "/identidade-gateway/api/v1/eol-autenticacao-sondagem/"
        "dados-acesso/usuario/{login}/perfil/{perfil}"
    )
    operacao = schema["paths"][caminho]["get"]

    assert operacao["security"] == [{"ApiKeyAuth": []}]
    assert {
        parametro["name"]: parametro["schema"]
        for parametro in operacao["parameters"]
        if parametro["in"] == "path" and parametro["required"]
    } == {
        "login": {"type": "string"},
        "perfil": {"type": "string", "format": "uuid"},
    }
    assert {"200", "400"} <= operacao["responses"].keys()
