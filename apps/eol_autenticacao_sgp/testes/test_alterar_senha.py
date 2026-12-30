"""Testes do serviço, da view e do contrato de alteração de senha do SGP."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import urlencode

import pytest
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from apps.eol_autenticacao_sgp.services import alterar_senha as servicos
from apps.provedores.contratos import UsuarioIdentidadeCompatibilidade
from apps.provedores.excecoes import (
    ProvedorIndisponivelError,
    SenhaForaPoliticaError,
    SenhaNoHistoricoError,
    TempoLimiteProvedorError,
)

_LOGIN = "1234567"
_SENHA = " Nova+Senha!123 "
_CONTA = UsuarioIdentidadeCompatibilidade(
    id="conta-1",
    login=_LOGIN,
    nome="Usuário teste",
    email=None,
    ativo=True,
)
_ROTA = "eol-autenticacao-sgp-alterar-senha"
_SERVICO_VIEW = "apps.eol_autenticacao_sgp.api.views.ServicoAlterarSenha"
_FORMATO_FORMULARIO = "application/x-www-form-urlencoded"
_CAMPOS = {"login": _LOGIN, "senha": _SENHA}
_FORMULARIO = urlencode(_CAMPOS)
_ERRO_GERAL = (
    "Houve um comportamento inesperado do sistema. Por favor, contate a SME."
)


@pytest.fixture
def provedor(settings: Any) -> Iterator[MagicMock]:
    """Isola a consulta e a gravação de credenciais no Keycloak."""
    settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO = "Padrao-{sufixo_login}"
    with patch.object(servicos, "obter_provedor_identidade") as obter:
        obter.return_value.buscar_usuario_compatibilidade.return_value = _CONTA
        yield obter.return_value


@pytest.fixture
def cliente(settings: Any) -> APIClient:
    """Configura um cliente com a API Key do Gateway."""
    settings.API_KEY = "chave-teste"
    settings.API_KEY_HEADER = "X-API-Key"
    api = APIClient()
    api.credentials(HTTP_X_API_KEY="chave-teste")
    return api


@pytest.fixture
def servico() -> Iterator[MagicMock]:
    """Isola a view do serviço de alteração de senha."""
    with patch(_SERVICO_VIEW) as criar:
        yield criar


class TestServicoAlterarSenha:
    """Cobre as regras da alteração de senha e os erros do provedor."""

    def test_altera_senha_preservando_o_valor(
        self, provedor: MagicMock
    ) -> None:
        """Envia ao Keycloak o identificador da conta e a senha original."""
        servicos.ServicoAlterarSenha().alterar(login=_LOGIN, senha=_SENHA)

        provedor.buscar_usuario_compatibilidade.assert_called_once_with(
            login=_LOGIN
        )
        provedor.alterar_senha.assert_called_once_with(
            usuario_id=_CONTA.id, senha=_SENHA
        )

    @pytest.mark.parametrize("conta", [None, replace(_CONTA, ativo=False)])
    def test_rejeita_conta_ausente_ou_inativa(
        self,
        provedor: MagicMock,
        conta: UsuarioIdentidadeCompatibilidade | None,
    ) -> None:
        """Aplica a mesma recusa para conta inexistente ou desabilitada."""
        provedor.buscar_usuario_compatibilidade.return_value = conta

        with pytest.raises(servicos.AlterarSenhaError) as erro:
            servicos.ServicoAlterarSenha().alterar(login=_LOGIN, senha=_SENHA)

        assert erro.value.motivo == "usuario_nao_encontrado"
        provedor.alterar_senha.assert_not_called()

    def test_rejeita_senha_padrao(self, provedor: MagicMock) -> None:
        """Valida o formato configurado antes de tentar gravar a senha."""
        with pytest.raises(servicos.AlterarSenhaError) as erro:
            servicos.ServicoAlterarSenha().alterar(
                login=_LOGIN, senha="Padrao-4567"
            )

        assert erro.value.motivo == "senha_padrao"
        provedor.alterar_senha.assert_not_called()

    def test_timeout_da_consulta(self, provedor: MagicMock) -> None:
        """Propaga o motivo de timeout sem tentar gravar a senha."""
        provedor.buscar_usuario_compatibilidade.side_effect = (
            TempoLimiteProvedorError()
        )

        with pytest.raises(servicos.AlterarSenhaError) as erro:
            servicos.ServicoAlterarSenha().alterar(login=_LOGIN, senha=_SENHA)

        assert erro.value.motivo == "timeout"
        provedor.alterar_senha.assert_not_called()

    @pytest.mark.parametrize(
        ("erro_provedor", "motivo"),
        [
            (SenhaNoHistoricoError, "senha_no_historico"),
            (SenhaForaPoliticaError, "senha_fora_politica"),
            (ProvedorIndisponivelError, "integracao"),
        ],
    )
    def test_traduz_falhas_na_gravacao(
        self,
        provedor: MagicMock,
        erro_provedor: type[Exception],
        motivo: servicos.MotivoFalha,
    ) -> None:
        """Converte falhas do provedor em motivos do serviço."""
        provedor.alterar_senha.side_effect = erro_provedor

        with pytest.raises(servicos.AlterarSenhaError) as erro:
            servicos.ServicoAlterarSenha().alterar(login=_LOGIN, senha=_SENHA)

        assert erro.value.motivo == motivo
        assert isinstance(erro.value.__cause__, erro_provedor)


class TestAlterarSenhaView:
    """Cobre a entrada e os retornos HTTP do endpoint AlterarSenha."""

    def test_formulario_valido_retorna_200_sem_corpo(
        self, cliente: APIClient, servico: MagicMock
    ) -> None:
        """Encaminha o formulário válido e responde com corpo vazio."""
        resposta = cliente.post(
            reverse(_ROTA), _FORMULARIO, content_type=_FORMATO_FORMULARIO
        )

        assert resposta.status_code == 200
        assert resposta.content == b""
        servico.return_value.alterar.assert_called_once_with(**_CAMPOS)

    @pytest.mark.parametrize(
        ("campos", "campo_invalido"),
        [
            ({"senha": _SENHA}, "login"),
            ({"login": _LOGIN}, "senha"),
            ({**_CAMPOS, "login": " "}, "login"),
            ({**_CAMPOS, "senha": ""}, "senha"),
            ({**_CAMPOS, "login": "1" * 21}, "login"),
            ({**_CAMPOS, "senha": "a" * 101}, "senha"),
        ],
    )
    def test_formulario_invalido_retorna_erros_por_campo(
        self,
        cliente: APIClient,
        servico: MagicMock,
        campos: dict[str, str],
        campo_invalido: str,
    ) -> None:
        """Rejeita entradas inválidas antes de chamar o serviço."""
        resposta = cliente.post(
            reverse(_ROTA), urlencode(campos), content_type=_FORMATO_FORMULARIO
        )

        assert resposta.status_code == 400
        assert resposta.json()[campo_invalido]
        servico.assert_not_called()

    @pytest.mark.parametrize("chave", [None, "invalida"])
    def test_exige_api_key(
        self, cliente: APIClient, servico: MagicMock, chave: str | None
    ) -> None:
        """Retorna 401 com detail para chave ausente ou inválida."""
        credenciais = {} if chave is None else {"HTTP_X_API_KEY": chave}
        cliente.credentials(**credenciais)

        resposta = cliente.post(
            reverse(_ROTA), _FORMULARIO, content_type=_FORMATO_FORMULARIO
        )

        assert resposta.status_code == 401
        assert resposta.json()["detail"]
        servico.assert_not_called()

    @pytest.mark.parametrize("formato", ["json", "multipart"])
    def test_rejeita_outros_formatos_de_entrada(
        self, cliente: APIClient, servico: MagicMock, formato: str
    ) -> None:
        """Retorna 415 para conteúdo fora do contrato de entrada."""
        resposta = cliente.post(reverse(_ROTA), _CAMPOS, format=formato)

        assert resposta.status_code == 415
        assert resposta.json()["detail"]
        servico.assert_not_called()

    def test_rejeita_formato_de_resposta_indisponivel(
        self, cliente: APIClient, servico: MagicMock
    ) -> None:
        """Retorna 406 para um tipo de resposta indisponível."""
        resposta = cliente.post(
            reverse(_ROTA),
            _FORMULARIO,
            content_type=_FORMATO_FORMULARIO,
            HTTP_ACCEPT="text/plain",
        )

        assert resposta.status_code == 406
        assert resposta.json()["detail"]
        servico.assert_not_called()

    @pytest.mark.parametrize(
        ("motivo", "status_esperado", "mensagem"),
        [
            ("usuario_nao_encontrado", 401, "Usuário ou senha incorretos."),
            (
                "senha_padrao",
                401,
                "A nova senha não pode ser uma senha padrão",
            ),
            (
                "senha_no_historico",
                401,
                "A nova senha não pode ser uma das ultimas 5 anteriores",
            ),
            (
                "senha_fora_politica",
                401,
                "A nova senha não atende a política de segurança.",
            ),
            ("integracao", 400, _ERRO_GERAL),
            ("timeout", 400, _ERRO_GERAL),
        ],
    )
    def test_falhas_do_servico_retornam_string_json(
        self,
        cliente: APIClient,
        servico: MagicMock,
        motivo: servicos.MotivoFalha,
        status_esperado: int,
        mensagem: str,
    ) -> None:
        """Retorna o status e a mensagem correspondentes ao motivo."""
        servico.return_value.alterar.side_effect = servicos.AlterarSenhaError(
            motivo
        )

        resposta = cliente.post(
            reverse(_ROTA), _FORMULARIO, content_type=_FORMATO_FORMULARIO
        )

        assert resposta.status_code == status_esperado
        assert resposta.json() == mensagem

    def test_falha_inesperada_retorna_400(
        self, cliente: APIClient, servico: MagicMock
    ) -> None:
        """Traduz exceções inesperadas para a mensagem genérica."""
        servico.side_effect = RuntimeError("falha simulada")

        resposta = cliente.post(
            reverse(_ROTA), _FORMULARIO, content_type=_FORMATO_FORMULARIO
        )

        assert resposta.status_code == 400
        assert resposta.json() == _ERRO_GERAL

    def test_schema_documenta_formulario_api_key_e_respostas(
        self, settings: Any
    ) -> None:
        """Confere o contrato da operação no schema exibido pelo Swagger."""
        schema = SchemaGenerator().get_schema(request=None, public=True)
        assert schema is not None
        operacao = schema["paths"][reverse(_ROTA)]["post"]
        requisicao = operacao["requestBody"]
        assert requisicao["required"] is True
        assert set(requisicao["content"]) == {_FORMATO_FORMULARIO}
        entrada = requisicao["content"][_FORMATO_FORMULARIO]["schema"]
        nome_formulario = entrada["$ref"].rsplit("/", 1)[-1]
        componentes = schema["components"]
        formulario = componentes["schemas"][nome_formulario]
        assert set(formulario["required"]) == {"login", "senha"}
        assert formulario["properties"]["login"]["maxLength"] == 20
        assert formulario["properties"]["senha"]["maxLength"] == 100
        assert formulario["properties"]["senha"]["writeOnly"] is True

        assert operacao["security"] == [{"ApiKeyAuth": []}]
        assert componentes["securitySchemes"]["ApiKeyAuth"] == {
            "type": "apiKey",
            "in": "header",
            "name": settings.API_KEY_HEADER,
        }

        respostas = operacao["responses"]
        assert set(respostas) == {"200", "400", "401"}
        assert "content" not in respostas["200"]
        for codigo in ("400", "401"):
            alternativas = respostas[codigo]["content"]["application/json"][
                "schema"
            ]["oneOf"]
            assert {opcao["type"] for opcao in alternativas} == {
                "string",
                "object",
            }
