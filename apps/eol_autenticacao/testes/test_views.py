"""Testes das views do EOL autenticação."""

from __future__ import annotations

import json
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.eol_autenticacao.api.views import AlterarSenhaView
from apps.eol_autenticacao.services import autenticao_externa as servico

_ROTA = "eol_autenticacao:eol-autenticacao-externa"
_BASE = "/identidade-gateway/api/v1/eol-autenticacao/"
_ID_CORESSO = "11111111-2222-4333-8444-555555555555"
_ID_GRUPO = "22222222-3333-4444-8555-666666666666"
_ERRO_GERAL = (
    "Houve um comportamento inesperado do sistema. "
    "Por favor, contate a SME."
)

_DADOS_RETORNO = {
    "usuarioId": _ID_CORESSO,
    "nome": "Maria Silva",
    "codigoRf": "1234567",
    "numeroDocumento": "00123456789",
    "email": "maria@example.com",
    "perfis": [_ID_GRUPO],
    "cargos": [{"codigo": 1, "nome": "Professor"}],
    "cargosSobrePosto": [],
    "unidadesLotacao": [{"codigo": "123", "nomeUnidade": "EMEF Exemplo"}],
    "unidadeExercicio": None,
}


@pytest.fixture
def cliente(settings: Any) -> APIClient:
    """Configura cliente HTTP com a API Key esperada.

    Args:
        settings: Configurações isoladas do Django.

    Returns:
        Cliente DRF autenticado para os testes.
    """
    settings.API_KEY = "chave-teste"
    settings.API_KEY_HEADER = "X-API-Key"
    api = APIClient()
    api.credentials(HTTP_X_API_KEY="chave-teste")
    return api


@pytest.fixture
def servico_mocado() -> Generator[MagicMock, None, None]:
    """Isola a view das chamadas ao serviço e às integrações."""
    with patch(
        "apps.eol_autenticacao.api.views.ServicoAutenticacaoExterna"
    ) as classe:
        yield classe.return_value


def _entrada(**alteracoes: object) -> dict:
    """Cria a requisição válida de autenticação externa.

    Args:
        **alteracoes: Campos que serão sobrescritos no corpo.

    Returns:
        Dados da requisição com as alterações recebidas.
    """
    return {
        "usuario": "1234567",
        "senha": "senha-teste",
        "codigoSistema": 42,
        **alteracoes,
    }


class TestAutenticacaoExternaView:
    """Valida a borda HTTP e o contrato público do endpoint."""

    def test_sucesso_retorna_dez_campos_do_legado(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Serializa o ID CoreSSO e os dados funcionais no HTTP 200."""
        servico_mocado.autenticar.return_value = _DADOS_RETORNO.copy()

        resposta = cliente.post(reverse(_ROTA), _entrada(), format="json")

        assert resposta.status_code == 200
        assert resposta.json() == _DADOS_RETORNO
        assert len(resposta.json()) == 10
        servico_mocado.autenticar.assert_called_once_with(
            usuario="1234567",
            senha="senha-teste",
            codigo_sistema=42,
        )

    @pytest.mark.parametrize(
        "credenciais",
        [
            {},
            {"HTTP_X_API_KEY": "incorreta"},
            {"HTTP_X_API_EOL_KEY": "chave-teste"},
        ],
    )
    def test_rejeita_api_key_ausente_ou_invalida(
        self,
        settings: Any,
        servico_mocado: MagicMock,
        credenciais: dict[str, str],
    ) -> None:
        """Não chama o serviço quando a API Key não é válida.

        Args:
            settings: Configurações isoladas da aplicação.
            servico_mocado: Serviço de autenticação simulado.
            credenciais: Headers enviados pelo cliente HTTP.
        """
        settings.API_KEY = "chave-teste"
        settings.API_KEY_HEADER = "X-API-Key"

        cliente = APIClient()
        cliente.credentials(**credenciais)

        resposta = cliente.post(
            reverse(_ROTA),
            _entrada(),
            format="json",
        )

        assert resposta.status_code == 401
        servico_mocado.autenticar.assert_not_called()

    def test_respeita_header_configurado(
        self,
        settings: Any,
        servico_mocado: MagicMock,
    ) -> None:
        """Utiliza o nome da API Key configurado no Gateway."""
        settings.API_KEY = "chave-teste"
        settings.API_KEY_HEADER = "X-Identidade-Key"
        servico_mocado.autenticar.return_value = _DADOS_RETORNO.copy()

        resposta = APIClient().post(
            reverse(_ROTA),
            _entrada(),
            format="json",
            HTTP_X_IDENTIDADE_KEY="chave-teste",
        )

        assert resposta.status_code == 200
        servico_mocado.autenticar.assert_called_once()

    @pytest.mark.parametrize(
        "dados",
        [
            {"codigoSistema": "nao-inteiro"},
            {"codigoSistema": 2**64},
        ],
    )
    def test_valida_tipo_e_limites_do_codigo_sistema(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
        dados: dict,
    ) -> None:
        """Rejeita códigos inválidos antes de executar o serviço.

        Args:
            cliente: Cliente autenticado da API.
            servico_mocado: Serviço de autenticação simulado.
            dados: Campos inválidos da requisição.
        """
        resposta = cliente.post(
            reverse(_ROTA), _entrada(**dados), format="json"
        )

        assert resposta.status_code == 400
        servico_mocado.autenticar.assert_not_called()

    @pytest.mark.parametrize("codigo", [None, 0])
    def test_sistema_zero_preserva_status_legado(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
        codigo: int | None,
    ) -> None:
        """Mantém status 601 exigido pela regra de sistema inválido.

        Args:
            cliente: Cliente autenticado da API.
            servico_mocado: Serviço de autenticação simulado.
            codigo: Zero explícito ou código omitido no corpo.
        """
        entrada = _entrada()
        if codigo is None:
            entrada.pop("codigoSistema")
        else:
            entrada["codigoSistema"] = codigo
        servico_mocado.autenticar.side_effect = (
            servico.CodigoSistemaInvalidoError("Informe o código do sistema.")
        )

        resposta = cliente.post(reverse(_ROTA), entrada, format="json")

        assert resposta.status_code == 601
        assert resposta.json() == "Informe o código do sistema."
        servico_mocado.autenticar.assert_called_once_with(
            usuario="1234567",
            senha="senha-teste",
            codigo_sistema=0,
        )

    @pytest.mark.parametrize(
        ("erro", "mensagem"),
        [
            (
                servico.UsuarioExternoNaoEncontradoError,
                "Usuário não encontrado.",
            ),
            (
                servico.CredenciaisExternasInvalidasError,
                "Usuário ou senha incorretos.",
            ),
        ],
    )
    def test_erro_de_usuario_ou_senha_retorna_401(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
        erro: type[Exception],
        mensagem: str,
    ) -> None:
        """Mantém mensagem e status dos erros de autenticação.

        Args:
            cliente: Cliente autenticado da API.
            servico_mocado: Serviço de autenticação simulado.
            erro: Exceção de negócio simulada.
            mensagem: Mensagem esperada na resposta.
        """
        servico_mocado.autenticar.side_effect = erro(mensagem)

        resposta = cliente.post(reverse(_ROTA), _entrada(), format="json")

        assert resposta.status_code == 401
        assert resposta.json() == mensagem

    @pytest.mark.parametrize(
        "erro",
        [
            servico.ConsultaKeycloakExternaError("falha interna"),
            servico.DadosFuncionaisExternosError("servico indisponivel"),
            RuntimeError("detalhe tecnico"),
        ],
    )
    def test_erro_tecnico_retorna_mensagem_generica(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
        erro: Exception,
    ) -> None:
        """Não expõe detalhes das integrações nas respostas.

        Args:
            cliente: Cliente autenticado da API.
            servico_mocado: Serviço de autenticação simulado.
            erro: Falha técnica do serviço.
        """
        servico_mocado.autenticar.side_effect = erro

        resposta = cliente.post(reverse(_ROTA), _entrada(), format="json")

        assert resposta.status_code == 400
        assert resposta.json() == _ERRO_GERAL

    def test_usuario_ausente_e_repassado_como_none(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Aplica o default do serializer sem criar login artificial."""
        servico_mocado.autenticar.side_effect = (
            servico.UsuarioExternoNaoEncontradoError("Usuário não encontrado.")
        )
        entrada = _entrada()
        entrada.pop("usuario")

        resposta = cliente.post(reverse(_ROTA), entrada, format="json")

        assert resposta.status_code == 401
        servico_mocado.autenticar.assert_called_once_with(
            usuario=None,
            senha="senha-teste",
            codigo_sistema=42,
        )


@pytest.mark.parametrize("corpo", [{}, [], ""])
@override_settings(API_KEY="chave-teste", API_KEY_HEADER="X-API-Key")
def test_recuperacao_rejeita_login_ausente(corpo: object) -> None:
    """Rejeita login vazio ou tipos distintos de string JSON.

    Args:
        corpo: Valor inválido a ser recebido como corpo JSON.
    """
    with patch("apps.eol_autenticacao.api.views.solicitar") as solicitar:
        resposta = APIClient().post(
            f"{_BASE}RecuperarSenha/usuario?sistema=42",
            data=json.dumps(corpo),
            content_type="application/json",
            HTTP_X_API_KEY="chave-teste",
        )

    assert resposta.status_code == 400
    assert resposta.json() == "É necessario informar o login"
    solicitar.assert_not_called()


@override_settings(API_KEY="chave-teste", API_KEY_HEADER="X-API-Key")
def test_recuperacao_rejeita_codigo_sistema_nao_inteiro() -> None:
    """Rejeita código de sistema inválido antes de consultar o MS."""
    with patch("apps.eol_autenticacao.api.views.solicitar") as solicitar:
        resposta = APIClient().post(
            f"{_BASE}RecuperarSenha/usuario?sistema=invalido",
            data=json.dumps("1234567"),
            content_type="application/json",
            HTTP_X_API_KEY="chave-teste",
        )

    assert resposta.status_code == 400
    assert resposta.json() == "O sistema informado é inválido"
    solicitar.assert_not_called()


@override_settings(API_KEY="chave-teste", API_KEY_HEADER="X-API-Key")
def test_validacao_rejeita_token_nao_uuid() -> None:
    """Rejeita token fora do formato UUID sem consulta externa."""
    with patch("apps.eol_autenticacao.api.views.validar") as validar:
        resposta = APIClient().post(
            f"{_BASE}RecuperarSenha/token/validar",
            data=json.dumps("token-invalido"),
            content_type="application/json",
            HTTP_X_API_KEY="chave-teste",
        )

    assert resposta.status_code == 400
    assert resposta.json() == "O token informado é inválido"
    validar.assert_not_called()


def test_alterar_senha_rejeita_estrutura_nao_formulario() -> None:
    """Protege a view contra um request sem dados de formulário."""
    requisicao = SimpleNamespace(data=[])

    with patch("apps.eol_autenticacao.api.views.alterar") as alterar:
        resposta = AlterarSenhaView().post(requisicao)

    assert resposta.status_code == 400
    assert resposta.data == "Formato de solicitação inválido."
    alterar.assert_not_called()
