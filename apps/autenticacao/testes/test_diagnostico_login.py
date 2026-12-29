"""Validação e tratamento de falhas do login nativo."""

from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from django.test import override_settings
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from keycloak.exceptions import (
    KeycloakConnectionError,
    KeycloakGetError,
    KeycloakPostError,
)
from requests.exceptions import ReadTimeout
from rest_framework.test import APIClient

if TYPE_CHECKING:
    from rest_framework.response import _MonkeyPatchedResponse

_ADMIN = "apps.autenticacao.keycloak_admin.obter_admin_keycloak"
_OIDC = "apps.autenticacao.keycloak_admin.obter_openid_keycloak"
_LOG = "apps.core.diagnostico.logger"
_CORPO = {"login": "usuario-teste", "senha": "senha-privada"}


@override_settings(API_KEY="teste")
def _login(corpo: dict[str, Any]) -> "_MonkeyPatchedResponse":
    """Envia credenciais à rota nativa com a chave de teste.

    Args:
        corpo: Dados simulados de entrada.

    Returns:
        Resposta da rota de login.
    """
    return APIClient().post(
        reverse("login"), corpo, format="json", HTTP_X_API_KEY="teste"
    )


@pytest.mark.parametrize(
    "corpo",
    [
        {},
        {"login": "", "senha": ""},
        {"login": " ", "senha": "preenchida"},
        {"login": "teste", "senha": "  "},
        {"login": 123, "senha": "teste"},
        {"login": "teste", "senha": 123},
        {"login": "teste", "senha": None},
    ],
)
def test_entrada_invalida_nao_chama_keycloak(corpo: dict[str, object]) -> None:
    """Recusa credenciais ausentes, vazias ou de tipo inválido."""
    with patch(_ADMIN) as admin:
        resposta = _login(corpo)
    assert resposta.status_code == 400
    assert resposta.json()
    admin.assert_not_called()


@pytest.mark.parametrize("senha", [" abc ", "string"])
def test_preserva_espacos_da_senha_e_normaliza_login(senha: str) -> None:
    """Encaminha a senha sem alterações e sem reservar valores do Swagger.

    Args:
        senha: Texto informado no login.
    """
    with patch(_ADMIN) as admin, patch(_OIDC) as oidc:
        admin.return_value.get_users.return_value = [{"username": "string"}]
        oidc.return_value.token.side_effect = KeycloakPostError(
            "conteudo-privado", 401, b'{"error":"invalid_grant"}'
        )
        resposta = _login({"login": " string ", "senha": senha})
    admin.return_value.get_users.assert_called_once_with(
        query={"username": "string", "exact": True}
    )
    oidc.return_value.token.assert_called_once_with("string", senha)
    assert resposta.status_code == 401
    assert resposta.json() == {"detalhe": "Usuário ou senha incorretos."}


@pytest.mark.parametrize(
    "codigo,esperado", [(504, 504), (403, 502), (500, 502)]
)
def test_falha_na_consulta_administrativa(codigo: int, esperado: int) -> None:
    """Classifica a falha de busca e registra somente metadados seguros."""
    with patch(_ADMIN) as admin, patch(_OIDC) as oidc, patch(_LOG) as log:
        admin.return_value.get_users.side_effect = KeycloakGetError(
            "conteudo-privado", codigo, b"<html>conteudo-privado</html>"
        )
        resposta = _login(_CORPO)
    assert resposta.status_code == esperado
    oidc.assert_not_called()
    log.error.assert_called_once()
    campos = log.error.call_args.kwargs
    assert campos["operacao"] == "login"
    assert campos["causa"] == "KeycloakGetError"
    assert campos["upstream_status_code"] == codigo
    assert any(
        "buscar_usuario_por_login" in linha for linha in campos["pilha"]
    )
    for dado in (*_CORPO.values(), "conteudo-privado", "<html>"):
        assert dado not in str(log.mock_calls)
        assert dado not in str(resposta.json())


def test_timeout_encadeado_na_emissao_do_token() -> None:
    """Detecta timeout de transporte encapsulado pelo cliente Keycloak."""
    erro = KeycloakConnectionError("conteudo-privado")
    erro.__cause__ = ReadTimeout("endereco-privado")
    with patch(_ADMIN) as admin, patch(_OIDC) as oidc, patch(_LOG) as log:
        admin.return_value.get_users.return_value = [{"username": "teste"}]
        oidc.return_value.token.side_effect = erro
        resposta = _login(_CORPO)
    assert resposta.status_code == 504
    assert log.error.call_args.kwargs["excecoes"] == [
        "EmissaoTokenError",
        "KeycloakConnectionError",
        "ReadTimeout",
    ]
    assert "privado" not in str(log.mock_calls)


@pytest.mark.parametrize(
    "falha",
    [
        KeycloakPostError("privado", 401, b'{"error":"invalid_client"}'),
        KeycloakPostError("privado", 400, b"<html>"),
        KeycloakPostError("privado", 503),
        {"access_token": "privado"},
        b"resposta invalida",
    ],
)
def test_erro_do_cliente_ou_token_incompleto(falha: object) -> None:
    """Falhas técnicas não são confundidas com senha incorreta."""
    with patch(_ADMIN) as admin, patch(_OIDC) as oidc:
        admin.return_value.get_users.return_value = [{"username": "teste"}]
        if isinstance(falha, Exception):
            oidc.return_value.token.side_effect = falha
        else:
            oidc.return_value.token.return_value = falha
        resposta = _login(_CORPO)
    assert resposta.status_code == 502
    assert resposta.json() == {
        "detalhe": "Provedor de identidade indisponível."
    }


def test_schema_login_documenta_respostas() -> None:
    """Documenta os retornos públicos e protege a senha no Swagger."""
    schema = SchemaGenerator().get_schema(request=None, public=True)
    operacao = schema["paths"][reverse("login")]["post"]
    assert set(operacao["responses"]) == {
        "200",
        "204",
        "400",
        "401",
        "502",
        "504",
    }
    campos = schema["components"]["schemas"]["LoginRequest"]["properties"]
    assert campos["senha"]["writeOnly"] is True
    assert all("default" not in campo for campo in campos.values())
    json = operacao["requestBody"]["content"]["application/json"]
    assert [item["value"] for item in json["examples"].values()] == [
        {"login": "", "senha": ""}
    ]
