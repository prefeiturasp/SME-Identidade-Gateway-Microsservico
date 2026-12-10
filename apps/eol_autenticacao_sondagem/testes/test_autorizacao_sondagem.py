"""Testes da autorização da Sondagem pela rota HTTP do Gateway."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any
from unittest.mock import Mock, patch
from uuid import UUID

import httpx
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
_EMISSAO = "/api/v1/token/sondagem/"
_PACOTE = {
    "token": "token-recebido",
    "dataExpiracaoToken": "2026-08-31T12:00:00Z",
    "permissoes": [10, 12],
}
_ENTRADA = {
    "id_conta": _CONTA.id,
    "login": _LOGIN,
    "nome": _CONTA.nome,
    "rf": _CONTA.rf,
    "perfil": str(_PERFIL),
    "acessos": _ACESSOS,
}
_SERVICO = "apps.eol_autenticacao_sondagem.services.autorizacao"
_CLIENTE = "apps.eol_autenticacao_sondagem.services.clientes.get_api_client"


@pytest.fixture
def integracoes(settings: Any) -> Iterator[Mock]:
    """Configura a rota e simula os provedores e o cliente do MS-Token.

    Args:
        settings: Configurações do Django isoladas para o teste.
    """
    settings.API_KEY = _API_KEY
    settings.API_KEY_HEADER = "X-API-Key"
    settings.TOKEN_MS_URL = "https://token.test"

    dependencias = Mock()
    dependencias.identidade.buscar_usuario_compatibilidade.return_value = (
        _CONTA
    )
    dependencias.autorizacao.consultar.return_value = _ACESSOS
    dependencias.token.post.return_value = httpx.Response(200, json=_PACOTE)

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


def test_repassa_pacote_emitido_em_uma_chamada(integracoes: Mock) -> None:
    """Repassa o pacote recebido sem recalcular a expiração.

    Args:
        integracoes: Provedores e cliente do ms-token simulados.
    """
    resposta = _requisitar()

    assert resposta.status_code == status.HTTP_200_OK
    assert resposta.json() == _PACOTE
    integracoes.identidade.buscar_usuario_compatibilidade.assert_called_once_with(
        _LOGIN
    )
    integracoes.autorizacao.consultar.assert_called_once_with(_PERFIL)
    integracoes.obter_cliente.assert_called_once_with("token")
    integracoes.token.post.assert_called_once_with(
        f"/identidade-token{_EMISSAO}", payload=_ENTRADA, tentativa_unica=True
    )


def test_emite_quando_url_base_inclui_prefixo(
    settings: Any, integracoes: Mock
) -> None:
    """Usa o caminho relativo quando a URL do MS-Token já tem prefixo.

    Args:
        settings: Configurações do Django para alterar a URL do ms-token.
        integracoes: Provedores e cliente do ms-token simulados.
    """
    settings.TOKEN_MS_URL = "https://token.test/identidade-token/"

    resposta = _requisitar()

    assert resposta.status_code == status.HTTP_200_OK
    integracoes.token.post.assert_called_once_with(
        _EMISSAO, payload=_ENTRADA, tentativa_unica=True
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
        httpx.Response(200, json={**_PACOTE, "permissoes": ["10"]}),
        httpx.Response(200, json={**_PACOTE, "permissoes": [True]}),
        httpx.Response(
            200, json={**_PACOTE, "dataExpiracaoToken": "invalida"}
        ),
        httpx.Response(200, json={**_PACOTE, "token": ""}),
        httpx.Response(422, json={"codigo": "outro"}),
    ],
)
def test_falhas_na_emissao(
    integracoes: Mock, resultado: httpx.Response | Exception
) -> None:
    """Converte falhas do MS-Token na mensagem legada sem emitir o JWT.

    Args:
        integracoes: Provedores e cliente do ms-token simulados.
        resultado: Resposta HTTP ou exceção simulada na chamada de emissão.
    """
    if isinstance(resultado, Exception):
        integracoes.token.post.side_effect = resultado
    else:
        integracoes.token.post.return_value = resultado

    resposta = _requisitar()

    assert resposta.status_code == status.HTTP_400_BAD_REQUEST
    assert resposta.json() == _FALHA_TECNICA


def test_conta_desativada_durante_emissao(integracoes: Mock) -> None:
    """Preserva a recusa legada se o gateway negar a confirmação.

    Args:
        integracoes: Provedores e cliente do ms-token simulados.
    """
    integracoes.token.post.return_value = httpx.Response(
        422, json={"codigo": "conta_invalida"}
    )
    resposta = _requisitar()
    assert resposta.status_code == status.HTTP_400_BAD_REQUEST
    assert resposta.json() == "Usuário não encontrado."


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
