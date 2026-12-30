"""Testes HTTP das views de dados do usuário e validação de e-mail do SGP."""

from __future__ import annotations

import json
from collections.abc import Generator
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, call, patch
from urllib.parse import urlencode
from uuid import UUID

import httpx
import pytest
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from keycloak.exceptions import KeycloakError, KeycloakPutError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APIClient

from apps.eol_autenticacao_sgp.services.autenticacao_sgp import (
    ConsultaAbrangenciaError,
)
from apps.provedores.contratos import UsuarioIdentidadeCompatibilidade
from apps.provedores.excecoes import (
    ContaNaoEncontradaError,
    ProvedorIndisponivelError,
    TempoLimiteProvedorError,
)

_EMAIL = "Email+SGP@Example.com"
_OBTER_ADMIN = "keycloak.KeycloakAdmin"

_SERVICO = "apps.eol_autenticacao_sgp.api.views.ServicoDadosUsuario"
_NOME_ROTA = "eol-autenticacao-sgp-dados-usuario"
_ERRO_GERAL = (
    "Houve um comportamento inesperado do sistema. "
    "Por favor, contate a SME."
)

_DADOS_USUARIO = {
    "cpf": "00123456789",
    "nome": "USUARIO TESTE",
    "codigoRf": "1234567",
    "email": "usuario@exemplo.com",
    "dreCodigo": None,
    "emailValido": True,
}

_DADOS_DRE = {
    "cpf": None,
    "nome": None,
    "codigoRf": None,
    "email": None,
    "dreCodigo": "108600",
    "emailValido": False,
}

_ROTA_ACESSO = "eol-autenticacao-sgp-dados-acesso"
_LOGIN_ACESSO = "1234567"
_PERFIL_ACESSO = UUID("aaaaaaaa-0000-0000-0000-000000000001")
_SERVICO_ACESSO = "apps.eol_autenticacao_sgp.services.autenticacao_sgp"

_EMISSAO_ACESSO = "/identidade-token/api/v1/token/sgp/"

_CONTA_ACESSO = UsuarioIdentidadeCompatibilidade(
    id="338651b8-fc20-46f2-99e0-cffba99efa91",
    login=_LOGIN_ACESSO,
    nome="Maria Silva",
    email=None,
    ativo=True,
    rf=_LOGIN_ACESSO,
)

_ADMIN_ACESSO = UsuarioIdentidadeCompatibilidade(
    id="238651b8-fc20-46f2-99e0-cffba99efa91",
    login="7654321",
    nome="João Silva",
    email=None,
    ativo=True,
    rf="7654321",
)

_CONCESSOES_ACESSO = [
    {
        "recurso": {
            "id": "recurso-30",
            "atributos": {
                "coresso_sis_id": ["1000"],
                "coresso_mod_id": ["30"],
                "modulo_raiz": ["true"],
            },
        },
        "acoes": ["consultar"],
    }
]

_PACOTE_ACESSO = {
    "token": "token-recebido",
    "dataExpiracaoToken": "2026-08-31T12:00:00Z",
    "permissoes": [101, 102],
}

_ENTRADA_ACESSO = {
    "id_conta": _CONTA_ACESSO.id,
    "login": _LOGIN_ACESSO,
    "nome": _CONTA_ACESSO.nome,
    "rf": _CONTA_ACESSO.login,
    "perfil": str(_PERFIL_ACESSO),
    "acessos": _CONCESSOES_ACESSO,
    "login_adm": None,
    "nome_adm": None,
}

_ROTA_ALTERAR_EMAIL_SGP = "eol-autenticacao-sgp-alterar-email"
_ROTA_USUARIO_EXISTE_SGP = "eol-autenticacao-sgp-usuario-existe-coresso"

_LOGIN_SGP = "1234567"
_EMAIL_ANTIGO_SGP = "antigo@example.com"
_EMAIL_NOVO_SGP = "novo@example.com"

_DADOS_ALTERAR_EMAIL_SGP = {
    "Usuario": _LOGIN_SGP,
    "Email": _EMAIL_NOVO_SGP,
}

_ERRO_SQL = (
    "Houve um problema na conexão com o banco do EOL. "
    "Por favor, contate a SME."
)

_ID_USUARIO_CJ = "996268ee-39e3-e199-a791-00155d02e799"

_SERVICO_ATRIBUICAO_CJ = (
    "apps.eol_autenticacao_sgp.api.views.atribuir_perfil_cj"
)

_SERVICO_REMOCAO_CJ = (
    "apps.eol_autenticacao_sgp.api.views.remover_perfil_cj"
)


def _url_validar_email_existente_sgp(
    login: str = "1234567",
    email: str = _EMAIL,
) -> str:
    """Monta a URL pelos parâmetros do contrato SGP."""
    url: str = reverse(
        "validar-email-existente", kwargs={"login": login, "email": email}
    )
    return url


@pytest.fixture
def cliente(settings: Any) -> APIClient:
    """Configura um cliente com a API Key habitual do gateway."""
    settings.API_KEY = "chave-teste"
    settings.API_KEY_HEADER = "X-API-Key"
    api = APIClient()
    api.credentials(HTTP_X_API_KEY="chave-teste")
    return api


@pytest.fixture
def servico_mocado() -> Generator[MagicMock, None, None]:
    """Simula o serviço de consulta utilizado pela view."""
    with patch(_SERVICO) as classe_servico:
        yield classe_servico.return_value


@pytest.fixture
def integracoes_acesso(
    settings: Any,
) -> Generator[MagicMock, None, None]:
    """Simula as integrações utilizadas na consulta de dados de acesso."""
    settings.TOKEN_MS_URL = "https://token.test"

    integracoes = MagicMock()

    integracoes.identidade.buscar_usuario_compatibilidade.return_value = (
        _CONTA_ACESSO
    )
    integracoes.autorizacao.consultar.return_value = _CONCESSOES_ACESSO
    integracoes.token.post.return_value = httpx.Response(
        200,
        json=_PACOTE_ACESSO,
    )

    with (
        patch(
            f"{_SERVICO_ACESSO}.obter_provedor_identidade",
            return_value=integracoes.identidade,
        ),
        patch(
            f"{_SERVICO_ACESSO}.obter_provedor_autorizacao",
            return_value=integracoes.autorizacao,
        ),
        patch(
            f"{_SERVICO_ACESSO}.get_api_client",
            return_value=integracoes.token,
        ) as obter_cliente,
    ):
        integracoes.obter_cliente = obter_cliente
        yield integracoes


@pytest.fixture
def admin_sgp(settings: Any) -> Generator[MagicMock, None, None]:
    """Isola a integração administrativa com o Keycloak."""
    settings.PROVEDOR_IDENTIDADE = "apps.provedores.keycloak.ProvedorKeycloak"

    with patch(_OBTER_ADMIN) as obter:
        admin = obter.return_value
        admin.get_users.return_value = [
            {
                "id": "conta-1",
                "username": _LOGIN_SGP,
                "email": _EMAIL_ANTIGO_SGP,
                "enabled": True,
            }
        ]
        yield admin


def _url(login: str = "1234567") -> str:
    """Retorna a URL de consulta a partir do nome da rota."""
    return str(reverse(_NOME_ROTA, kwargs={"login": login}))


def _verificar_consulta_usuario(
    servico_mocado: MagicMock,
    login: str = "1234567",
) -> None:
    """Confere uma única chamada ao serviço com o login esperado."""
    servico_mocado.carregar.assert_called_once()

    assert servico_mocado.carregar.call_args in (
        call(login),
        call(login=login),
    )


class TestDadosUsuarioView:
    """Valida respostas HTTP, serialização e autenticação da view."""

    def test_usuario_ativo_retorna_200_com_seis_campos(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Devolve o DTO cadastral do usuário ativo."""
        servico_mocado.carregar.return_value = _DADOS_USUARIO.copy()

        resposta = cliente.get(_url())

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.json() == _DADOS_USUARIO
        _verificar_consulta_usuario(servico_mocado)

    def test_usuario_ativo_sem_email_valido_retorna_200(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Preserva os campos nulos produzidos pelo serviço."""
        servico_mocado.carregar.return_value = {
            **_DADOS_USUARIO,
            "email": None,
            "emailValido": False,
        }

        resposta = cliente.get(_url())

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.json() == {
            **_DADOS_USUARIO,
            "email": None,
            "emailValido": False,
        }
        _verificar_consulta_usuario(servico_mocado)

    def test_dre_encontrada_retorna_200_com_dto_parcial(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Retorna somente a DRE quando não há usuário elegível."""
        servico_mocado.carregar.return_value = _DADOS_DRE.copy()

        resposta = cliente.get(_url())

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.json() == _DADOS_DRE
        _verificar_consulta_usuario(servico_mocado)

    def test_usuario_e_dre_ausentes_retorna_204_sem_corpo(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Retorna No Content quando nenhuma fonte encontra dados."""
        servico_mocado.carregar.return_value = None

        resposta = cliente.get(_url())

        assert resposta.status_code == status.HTTP_204_NO_CONTENT
        assert resposta.content == b""
        _verificar_consulta_usuario(servico_mocado)

    @pytest.mark.parametrize(
        "erro",
        [
            ConsultaAbrangenciaError("MS-Abrangência indisponível"),
            RuntimeError("Keycloak indisponível"),
            ValueError("Resposta inesperada"),
        ],
    )
    def test_falha_tecnica_retorna_400_com_mensagem_legada(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
        erro: Exception,
    ) -> None:
        """Converte falhas das integrações na mensagem pública prevista."""
        servico_mocado.carregar.side_effect = erro

        resposta = cliente.get(_url())

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert json.loads(resposta.content) == _ERRO_GERAL
        _verificar_consulta_usuario(servico_mocado)

    def test_sem_api_key_retorna_401_sem_consultar_servico(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Bloqueia requisições sem a API Key do Gateway."""
        cliente.credentials()

        resposta = cliente.get(_url())

        assert resposta.status_code == status.HTTP_401_UNAUTHORIZED
        servico_mocado.carregar.assert_not_called()

    def test_api_key_invalida_retorna_401_sem_consultar_servico(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Bloqueia requisições com API Key inválida."""
        cliente.credentials(HTTP_X_API_KEY="chave-invalida")

        resposta = cliente.get(_url())

        assert resposta.status_code == status.HTTP_401_UNAUTHORIZED
        servico_mocado.carregar.assert_not_called()

    def test_post_retorna_405_sem_consultar_servico(
        self,
        cliente: APIClient,
        servico_mocado: MagicMock,
    ) -> None:
        """Não permite método diferente de GET."""
        resposta = cliente.post(_url(), {}, format="json")

        assert resposta.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        servico_mocado.carregar.assert_not_called()


class TestValidarEmailExistenteView:
    """Valida a consulta de e-mail, autenticação e contrato da view."""

    @pytest.mark.parametrize(
        ("ids", "esperado"),
        [
            ([], False),
            (["conta-atual"], False),
            (["outra-conta"], True),
            (["conta-atual", "outra-conta"], True),
        ],
    )
    @patch(_OBTER_ADMIN)
    def test_retorna_booleano_no_path_atual_sem_redirecionar(
        self,
        obter_admin: MagicMock,
        cliente: APIClient,
        ids: list[str],
        esperado: bool,
    ) -> None:
        """Preserva a rota e exclui a conta por ID mesmo com login RF."""
        admin = obter_admin.return_value
        admin.get_users.side_effect = [
            [],
            [{"id": "conta-atual", "username": "username-diferente-do-rf"}],
            [
                {"id": conta_id, "enabled": False, "emailVerified": False}
                for conta_id in ids
            ],
        ]
        assert _url_validar_email_existente_sgp() == (
            "/identidade-gateway/api/v1/eol-autenticacao-sgp/"
            "1234567/ValidarEmailExistente/" + _EMAIL
        )

        resposta = cliente.get(_url_validar_email_existente_sgp())

        assert resposta.status_code == 200
        assert resposta.json() is esperado
        assert "Location" not in resposta

    @pytest.mark.parametrize(
        ("login", "email", "campo"),
        [("   ", _EMAIL, "login"), ("1234567", "invalido", "email")],
    )
    @patch(_OBTER_ADMIN)
    def test_entrada_invalida_nao_consulta_keycloak(
        self,
        obter_admin: MagicMock,
        cliente: APIClient,
        login: str,
        email: str,
        campo: str,
    ) -> None:
        """Rejeita parâmetros inválidos antes de consultar o provedor."""
        resposta = cliente.get(_url_validar_email_existente_sgp(login, email))

        assert resposta.status_code == 400
        assert campo in resposta.json()
        obter_admin.assert_not_called()

    @patch(_OBTER_ADMIN)
    def test_remove_somente_espacos_externos_dos_parametros(
        self, obter_admin: MagicMock, cliente: APIClient
    ) -> None:
        """Mantém a caixa e o sufixo do e-mail ao fazer a consulta exata."""
        admin = obter_admin.return_value
        admin.get_users.side_effect = [[{"id": "conta-atual"}], []]

        resposta = cliente.get(
            _url_validar_email_existente_sgp(" 1234567 ", f" {_EMAIL} ")
        )

        assert resposta.status_code == 200
        assert resposta.json() is False
        assert admin.get_users.call_args_list[0].kwargs["query"] == {
            "username": "1234567",
            "exact": True,
        }
        admin.get_users.assert_called_with(
            query={"email": _EMAIL, "exact": True}
        )

    @patch(_OBTER_ADMIN)
    def test_login_inexistente_retorna_404(
        self, obter_admin: MagicMock, cliente: APIClient
    ) -> None:
        """Não apresenta uma conta inexistente como e-mail disponível."""
        obter_admin.return_value.get_users.return_value = []

        resposta = cliente.get(_url_validar_email_existente_sgp())

        assert resposta.status_code == 404
        assert resposta.json() == {"erro": "Usuário não encontrado."}

    @pytest.mark.parametrize("etapa", ["cliente", "login", "email"])
    @patch(_OBTER_ADMIN)
    def test_falha_do_provedor_retorna_502_com_erro_generico(
        self, obter_admin: MagicMock, cliente: APIClient, etapa: str
    ) -> None:
        """Falhas não viram false nem expõem detalhes recebidos do SDK."""
        erro = KeycloakError("detalhe interno", response_code=500)
        if etapa == "cliente":
            obter_admin.side_effect = erro
        elif etapa == "login":
            obter_admin.return_value.get_users.side_effect = erro
        else:
            obter_admin.return_value.get_users.side_effect = [
                [{"id": "conta-atual"}],
                erro,
            ]

        resposta = cliente.get(_url_validar_email_existente_sgp())

        assert resposta.status_code == 502
        assert resposta.json() == {
            "erro": "Provedor de identidade indisponível."
        }
        assert "detalhe interno" not in resposta.content.decode()

    @patch(_OBTER_ADMIN)
    @patch("apps.provedores.fabrica.import_string")
    def test_utiliza_provedor_definido_nas_configuracoes(
        self,
        importar: MagicMock,
        obter_admin: MagicMock,
        cliente: APIClient,
        settings: Any,
    ) -> None:
        """Consulta o adaptador configurado sem instanciar o Keycloak."""
        settings.PROVEDOR_IDENTIDADE = "provedor_alternativo.Provedor"
        provedor = importar.return_value.return_value
        provedor.obter_id_por_login.return_value = "conta-atual"
        provedor.listar_ids_por_email.return_value = ["outra-conta"]

        resposta = cliente.get(_url_validar_email_existente_sgp())

        assert resposta.status_code == 200
        assert resposta.json() is True
        importar.assert_called_once_with(settings.PROVEDOR_IDENTIDADE)
        provedor.obter_id_por_login.assert_called_once_with("1234567")
        provedor.listar_ids_por_email.assert_called_once_with(_EMAIL)
        obter_admin.assert_not_called()

    @patch(_OBTER_ADMIN)
    def test_configuracao_invalida_retorna_502_com_erro_generico(
        self,
        obter_admin: MagicMock,
        cliente: APIClient,
        settings: Any,
    ) -> None:
        """Converte falhas ao carregar o adaptador para o contrato HTTP."""
        settings.PROVEDOR_IDENTIDADE = "adaptador_inexistente.Provedor"

        resposta = cliente.get(_url_validar_email_existente_sgp())

        assert resposta.status_code == 502
        assert resposta.json() == {
            "erro": "Provedor de identidade indisponível."
        }
        obter_admin.assert_not_called()

    @pytest.mark.parametrize(
        "headers",
        [
            {},
            {"HTTP_X_API_KEY": "invalida"},
            {"HTTP_X_API_EOL_KEY": "chave-teste"},
        ],
    )
    @patch(_OBTER_ADMIN)
    def test_exige_a_api_key_do_gateway(
        self,
        obter_admin: MagicMock,
        cliente: APIClient,
        headers: dict[str, str],
    ) -> None:
        """Rejeita chave ausente, inválida ou enviada só no header legado."""
        cliente.credentials(**headers)

        resposta = cliente.get(_url_validar_email_existente_sgp())

        assert resposta.status_code == 401
        obter_admin.assert_not_called()

    @patch(_OBTER_ADMIN)
    def test_respeita_header_de_api_key_configurado(
        self, obter_admin: MagicMock, cliente: APIClient, settings: Any
    ) -> None:
        """A configuração habitual do gateway continua definindo o header."""
        settings.API_KEY_HEADER = "X-Identidade-Key"
        cliente.credentials(HTTP_X_IDENTIDADE_KEY="chave-teste")
        obter_admin.return_value.get_users.side_effect = [
            [{"id": "conta-atual"}],
            [],
        ]

        resposta = cliente.get(_url_validar_email_existente_sgp())

        assert resposta.status_code == 200
        assert resposta.json() is False

    def test_schema_documenta_booleano_parametros_e_api_key(self) -> None:
        """O contrato documentado mantém o booleano e a chave do gateway."""
        schema = SchemaGenerator().get_schema(request=None, public=True)
        operacao = schema["paths"][
            "/identidade-gateway/api/v1/eol-autenticacao-sgp/"
            "{login}/ValidarEmailExistente/{email}"
        ]["get"]

        assert operacao["responses"]["200"]["content"]["application/json"][
            "schema"
        ] == {"type": "boolean"}
        assert operacao["security"] == [{"ApiKeyAuth": []}]
        assert {"404", "502"} <= operacao["responses"].keys()
        assert "504" not in operacao["responses"]
        parametros = {
            parametro["name"]: parametro
            for parametro in operacao["parameters"]
        }
        assert parametros["email"]["schema"]["format"] == "email"
        assert all(parametro["required"] for parametro in parametros.values())


class TestDadosAcessoSGPView:
    """Valida o contrato HTTP e a orquestração dos dados de acesso."""

    @staticmethod
    def _url(
        login: str = _LOGIN_ACESSO,
        perfil: str = str(_PERFIL_ACESSO),
    ) -> str:
        """Monta a rota de consulta dos dados de acesso.

        Args:
            login: Login informado na rota.
            perfil: GUID informado na rota.

        Returns:
            Caminho do endpoint de consulta dos dados de acesso.
        """
        return str(
            reverse(
                _ROTA_ACESSO,
                kwargs={"login": login, "perfil": perfil},
            )
        )

    @staticmethod
    def _conferir_erro_generico(resposta: Response) -> None:
        """Verifica o status e a mensagem genérica do legado.

        Args:
            resposta: Resposta HTTP produzida pelo gateway.
        """
        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert json.loads(resposta.content) == _ERRO_GERAL

        assert resposta["Content-Type"].split(";")[0] == "application/json"

    def test_repassa_pacote_emitido(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Retorna o pacote emitido sem recalcular sua expiração."""
        resposta = cliente.get(self._url())

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.json() == _PACOTE_ACESSO

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.assert_called_once_with(_LOGIN_ACESSO)

        integracoes_acesso.autorizacao.consultar.assert_called_once_with(
            _PERFIL_ACESSO
        )
        integracoes_acesso.obter_cliente.assert_called_once_with("token")

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload=_ENTRADA_ACESSO,
            tentativa_unica=True,
        )

        integracoes_acesso.identidade.alterar_nome.assert_not_called()
        integracoes_acesso.identidade.validar_credenciais.assert_not_called()

    def test_preserva_prefixo_do_ms_token(
        self,
        settings: Any,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Não duplica o prefixo configurado na URL do MS-Token."""
        settings.TOKEN_MS_URL = "https://token.test/identidade-token/"

        resposta = cliente.get(self._url())

        assert resposta.status_code == status.HTTP_200_OK

        integracoes_acesso.token.post.assert_called_once_with(
            "/api/v1/token/sgp/",
            payload=_ENTRADA_ACESSO,
            tentativa_unica=True,
        )

    @pytest.mark.parametrize(
        ("login_cadastrado", "rf"),
        [
            ("1234567", "1234567"),
            ("00123456789", None),
            ("00123456789", ""),
            ("00123456789", "7654321"),
        ],
    )
    def test_claim_rf_utiliza_login_cadastrado(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        login_cadastrado: str,
        rf: str | None,
    ) -> None:
        """Utiliza o login cadastrado na claim rf conforme o legado."""
        conta = replace(
            _CONTA_ACESSO,
            login=login_cadastrado,
            rf=rf,
        )

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.return_value = conta

        resposta = cliente.get(self._url(login=login_cadastrado))

        assert resposta.status_code == status.HTTP_200_OK

        consulta.assert_called_once_with(login_cadastrado)

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload={
                **_ENTRADA_ACESSO,
                "login": login_cadastrado,
                "rf": login_cadastrado,
            },
            tentativa_unica=True,
        )

    def test_preserva_login_da_requisicao_e_login_cadastrado(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Distingue o login solicitado do login cadastrado."""
        conta = replace(
            _CONTA_ACESSO,
            login="maria.silva",
            rf="1234567",
        )

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.return_value = conta

        resposta = cliente.get(self._url(login="MARIA.SILVA"))

        assert resposta.status_code == status.HTTP_200_OK

        consulta.assert_called_once_with("MARIA.SILVA")

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload={
                **_ENTRADA_ACESSO,
                "login": "MARIA.SILVA",
                "rf": "maria.silva",
            },
            tentativa_unica=True,
        )

    @pytest.mark.parametrize(
        "acoes",
        [
            (),
            ("UPDATE_PASSWORD",),
            ("VERIFY_EMAIL",),
            ("UPDATE_PASSWORD", "VERIFY_EMAIL"),
        ],
    )
    def test_conta_habilitada_com_acoes_obrigatorias(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        acoes: tuple[str, ...],
    ) -> None:
        """Permite contas habilitadas com ações obrigatórias pendentes."""
        conta = replace(
            _CONTA_ACESSO,
            precisa_atualizar_senha="UPDATE_PASSWORD" in acoes,
            acoes_obrigatorias=acoes,
        )

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.return_value = conta

        resposta = cliente.get(self._url())

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.json() == _PACOTE_ACESSO

        integracoes_acesso.token.post.assert_called_once()

        integracoes_acesso.identidade.alterar_nome.assert_not_called()
        integracoes_acesso.identidade.validar_credenciais.assert_not_called()

    @pytest.mark.parametrize(
        "conta",
        [
            None,
            replace(_CONTA_ACESSO, ativo=False),
            replace(
                _CONTA_ACESSO,
                ativo=False,
                precisa_atualizar_senha=True,
                acoes_obrigatorias=("UPDATE_PASSWORD",),
            ),
        ],
        ids=["ausente", "inativa", "inativa-com-troca-obrigatoria"],
    )
    def test_conta_ausente_ou_inativa(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        conta: UsuarioIdentidadeCompatibilidade | None,
    ) -> None:
        """Recusa contas ausentes ou desabilitadas."""
        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.return_value = conta

        resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)

        integracoes_acesso.autorizacao.consultar.assert_not_called()
        integracoes_acesso.token.post.assert_not_called()

    @pytest.mark.parametrize(
        "parametros",
        [
            {},
            {"nomeAdm": "João Silva"},
            {"loginAdm": "", "nomeAdm": "João Silva"},
            {"loginAdm": " ", "nomeAdm": "João Silva"},
        ],
    )
    def test_ignora_nome_administrativo_sem_login(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        parametros: dict[str, str],
    ) -> None:
        """Omite os dados administrativos quando não houver login."""
        resposta = cliente.get(self._url(), data=parametros)

        assert resposta.status_code == status.HTTP_200_OK

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.assert_called_once_with(_LOGIN_ACESSO)

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload=_ENTRADA_ACESSO,
            tentativa_unica=True,
        )

    @pytest.mark.parametrize(
        "parametros",
        [
            {"loginAdm": _ADMIN_ACESSO.login},
            {"loginAdm": _ADMIN_ACESSO.login, "nomeAdm": ""},
            {"loginAdm": _ADMIN_ACESSO.login, "nomeAdm": " "},
        ],
    )
    def test_consulta_nome_do_administrador(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        parametros: dict[str, str],
    ) -> None:
        """Consulta o nome administrativo quando não for informado."""
        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.side_effect = [_CONTA_ACESSO, _ADMIN_ACESSO]

        resposta = cliente.get(self._url(), data=parametros)

        assert resposta.status_code == status.HTTP_200_OK

        assert consulta.call_args_list == [
            call(_LOGIN_ACESSO),
            call(_ADMIN_ACESSO.login),
        ]

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload={
                **_ENTRADA_ACESSO,
                "login_adm": _ADMIN_ACESSO.login,
                "nome_adm": _ADMIN_ACESSO.nome,
            },
            tentativa_unica=True,
        )

    @pytest.mark.parametrize(
        "parametros",
        [
            {
                "loginAdm": "7654321",
                "nomeAdm": "João Silva",
            },
            {
                "LOGINADM": "7654321",
                "NOMEADM": "João Silva",
            },
            {
                "loginAdm": ["7654321", "9999999"],
                "nomeAdm": ["João Silva", "Outro nome"],
            },
        ],
    )
    def test_preserva_dados_administrativos_informados(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        parametros: dict[str, Any],
    ) -> None:
        """Utiliza os dados recebidos sem consultar o administrador."""
        resposta = cliente.get(self._url(), data=parametros)

        assert resposta.status_code == status.HTTP_200_OK

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.assert_called_once_with(_LOGIN_ACESSO)

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload={
                **_ENTRADA_ACESSO,
                "login_adm": "7654321",
                "nome_adm": "João Silva",
            },
            tentativa_unica=True,
        )

    @pytest.mark.parametrize(
        "administrador",
        [
            None,
            replace(_ADMIN_ACESSO, ativo=False),
        ],
        ids=["ausente", "inativo"],
    )
    def test_administrador_ausente_ou_inativo(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        administrador: UsuarioIdentidadeCompatibilidade | None,
    ) -> None:
        """Recusa a emissão quando o administrador não for encontrado."""
        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.side_effect = [_CONTA_ACESSO, administrador]

        resposta = cliente.get(
            self._url(),
            data={"loginAdm": _ADMIN_ACESSO.login},
        )

        self._conferir_erro_generico(resposta)

        integracoes_acesso.autorizacao.consultar.assert_not_called()
        integracoes_acesso.token.post.assert_not_called()

    def test_administrador_com_troca_obrigatoria(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Consulta administrador habilitado com senha pendente."""
        administrador = replace(
            _ADMIN_ACESSO,
            precisa_atualizar_senha=True,
            acoes_obrigatorias=("UPDATE_PASSWORD",),
        )

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.side_effect = [_CONTA_ACESSO, administrador]

        resposta = cliente.get(
            self._url(),
            data={"loginAdm": administrador.login},
        )

        assert resposta.status_code == status.HTTP_200_OK

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload={
                **_ENTRADA_ACESSO,
                "login_adm": administrador.login,
                "nome_adm": administrador.nome,
            },
            tentativa_unica=True,
        )

    def test_preserva_nome_administrativo_vazio(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Preserva um nome vazio retornado pelo provedor."""
        administrador = replace(_ADMIN_ACESSO, nome="")

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.side_effect = [_CONTA_ACESSO, administrador]

        resposta = cliente.get(
            self._url(),
            data={"loginAdm": administrador.login},
        )

        assert resposta.status_code == status.HTTP_200_OK

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload={
                **_ENTRADA_ACESSO,
                "login_adm": administrador.login,
                "nome_adm": "",
            },
            tentativa_unica=True,
        )

    def test_perfil_sem_acessos_elegiveis(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Delega ao MS-Token a validação dos acessos elegíveis."""
        integracoes_acesso.autorizacao.consultar.return_value = []

        integracoes_acesso.token.post.return_value = httpx.Response(
            400,
            json={"acessos": "Perfil sem acessos elegíveis."},
        )

        resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)

        integracoes_acesso.token.post.assert_called_once_with(
            _EMISSAO_ACESSO,
            payload={**_ENTRADA_ACESSO, "acessos": []},
            tentativa_unica=True,
        )

    def test_permissoes_vazias_com_token_emitido(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Preserva sucesso sem correspondências no catálogo."""
        pacote = {**_PACOTE_ACESSO, "permissoes": []}

        integracoes_acesso.token.post.return_value = httpx.Response(
            200,
            json=pacote,
        )

        resposta = cliente.get(self._url())

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.json() == pacote

    @pytest.mark.parametrize(
        "codigo",
        [204, 400, 401, 404, 422, 500, 503],
    )
    def test_emissao_recusada(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        codigo: int,
    ) -> None:
        """Converte as recusas internas no erro legado do SGP."""
        integracoes_acesso.token.post.return_value = httpx.Response(codigo)

        resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)

    @pytest.mark.parametrize(
        "pacote",
        [
            [],
            {},
            {**_PACOTE_ACESSO, "token": ""},
            {**_PACOTE_ACESSO, "token": " "},
            {**_PACOTE_ACESSO, "token": None},
            {**_PACOTE_ACESSO, "token": 123},
            {**_PACOTE_ACESSO, "permissoes": None},
            {**_PACOTE_ACESSO, "permissoes": [True]},
            {**_PACOTE_ACESSO, "permissoes": ["101"]},
            {**_PACOTE_ACESSO, "permissoes": [1.5]},
            {**_PACOTE_ACESSO, "dataExpiracaoToken": "invalida"},
            {**_PACOTE_ACESSO, "dataExpiracaoToken": None},
            {
                **_PACOTE_ACESSO,
                "dataExpiracaoToken": "2026-08-31T12:00:00",
            },
        ],
    )
    def test_resposta_incompativel_do_ms_token(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        pacote: Any,
    ) -> None:
        """Recusa pacotes fora do contrato de emissão."""
        integracoes_acesso.token.post.return_value = httpx.Response(
            200,
            json=pacote,
        )

        resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)

    @pytest.mark.parametrize(
        "conteudo",
        ["resposta invalida", "null"],
    )
    def test_resposta_invalida_do_ms_token(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        conteudo: str,
    ) -> None:
        """Recusa respostas sem um objeto JSON válido."""
        integracoes_acesso.token.post.return_value = httpx.Response(
            200,
            text=conteudo,
        )

        resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)

    @pytest.mark.parametrize(
        "erro",
        [
            httpx.ConnectError("interno"),
            httpx.ReadTimeout("interno"),
            httpx.InvalidURL("interno"),
        ],
    )
    def test_falhas_na_emissao(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        erro: Exception,
    ) -> None:
        """Converte falhas de comunicação em erro legado."""
        integracoes_acesso.token.post.side_effect = erro

        resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)

    @pytest.mark.parametrize(
        "erro",
        [
            ProvedorIndisponivelError("interno"),
            TempoLimiteProvedorError("interno"),
        ],
    )
    def test_falhas_no_provedor_de_identidade(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        erro: Exception,
    ) -> None:
        """Interrompe a emissão quando a identidade estiver indisponível."""
        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.side_effect = erro

        resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)

        integracoes_acesso.autorizacao.consultar.assert_not_called()
        integracoes_acesso.token.post.assert_not_called()

    def test_falha_na_consulta_administrativa(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Interrompe a emissão quando a consulta administrativa falhar."""
        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.side_effect = [
            _CONTA_ACESSO,
            ProvedorIndisponivelError("interno"),
        ]

        resposta = cliente.get(
            self._url(),
            data={"loginAdm": _ADMIN_ACESSO.login},
        )

        self._conferir_erro_generico(resposta)

        integracoes_acesso.autorizacao.consultar.assert_not_called()
        integracoes_acesso.token.post.assert_not_called()

    @pytest.mark.parametrize(
        "erro",
        [
            ProvedorIndisponivelError("interno"),
            TempoLimiteProvedorError("interno"),
            RuntimeError("interno"),
        ],
    )
    def test_falhas_no_provedor_de_autorizacao(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        erro: Exception,
    ) -> None:
        """Preserva o erro legado quando a consulta de acessos falhar."""
        integracoes_acesso.autorizacao.consultar.side_effect = erro

        resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)

        integracoes_acesso.token.post.assert_not_called()

    def test_registra_causa_original_sem_expor_dados(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Preserva o erro legado e localiza a falha antes da emissão."""
        erro = ProvedorIndisponivelError("conteudo-privado")
        erro.__cause__ = KeycloakError("conteudo-privado", 403)
        integracoes_acesso.autorizacao.consultar.side_effect = erro

        with patch("apps.core.diagnostico.logger") as log:
            resposta = cliente.get(self._url())

        self._conferir_erro_generico(resposta)
        integracoes_acesso.token.post.assert_not_called()
        log.error.assert_called_once()
        campos = log.error.call_args.kwargs
        assert campos["operacao"] == "dados_acesso_sgp"
        assert campos["motivo"] == "integracao"
        assert campos["upstream_status_code"] == 403
        assert campos["excecoes"] == [
            "DadosAcessoSGPError",
            "ProvedorIndisponivelError",
            "KeycloakError",
        ]
        assert "conteudo-privado" not in str(log.mock_calls)
        assert _LOGIN_ACESSO not in str(log.mock_calls)

    def test_perfil_invalido(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Valida o GUID antes de consultar as integrações."""
        resposta = cliente.get(self._url(perfil="invalido"))

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert set(resposta.json()) == {"perfil"}

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.assert_not_called()

        integracoes_acesso.autorizacao.consultar.assert_not_called()
        integracoes_acesso.token.post.assert_not_called()

    def test_login_em_branco(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Preserva a mensagem de obrigatoriedade do login."""
        resposta = cliente.get(self._url(login=" "))

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert resposta.json() == "Login obrigatório"

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.assert_not_called()

        integracoes_acesso.token.post.assert_not_called()

    def test_servico_sem_retorno(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Preserva o HTTP 204 previsto pelo controller legado."""
        with patch(
            f"{_SERVICO_ACESSO}.ServicoDadosAcessoSGP.carregar",
            return_value=None,
        ):
            resposta = cliente.get(self._url())

        assert resposta.status_code == status.HTTP_204_NO_CONTENT
        assert resposta.content == b""

        integracoes_acesso.token.post.assert_not_called()

    @pytest.mark.parametrize("chave", ["", "incorreta"])
    def test_exige_api_key(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
        chave: str,
    ) -> None:
        """Bloqueia consumidores não autenticados."""
        cliente.credentials(HTTP_X_API_KEY=chave)

        resposta = cliente.get(self._url())

        assert resposta.status_code == status.HTTP_401_UNAUTHORIZED

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.assert_not_called()

        integracoes_acesso.token.post.assert_not_called()

    def test_rejeita_metodo_post(
        self,
        cliente: APIClient,
        integracoes_acesso: MagicMock,
    ) -> None:
        """Disponibiliza a consulta exclusivamente por GET."""
        resposta = cliente.post(self._url())

        assert resposta.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

        consulta = integracoes_acesso.identidade.buscar_usuario_compatibilidade
        consulta.assert_not_called()

        integracoes_acesso.token.post.assert_not_called()


class TestAlterarEmailSGPView:
    """Valida a alteração de e-mail conforme o contrato legado."""

    @pytest.mark.parametrize("ativo", [True, False])
    @pytest.mark.parametrize(
        "email_atual",
        [_EMAIL_ANTIGO_SGP, _EMAIL_NOVO_SGP, None],
    )
    def test_altera_email(
        self,
        cliente: APIClient,
        admin_sgp: MagicMock,
        ativo: bool,
        email_atual: str | None,
    ) -> None:
        """Altera o e-mail independentemente da situação da conta."""
        admin_sgp.get_users.return_value[0].update(
            {
                "enabled": ativo,
                "email": email_atual,
            }
        )

        resposta = cliente.post(
            reverse(_ROTA_ALTERAR_EMAIL_SGP),
            _DADOS_ALTERAR_EMAIL_SGP,
            format="multipart",
        )

        payload: dict[str, str | bool] = {
            "email": _EMAIL_NOVO_SGP,
        }

        if email_atual != _EMAIL_NOVO_SGP:
            payload["emailVerified"] = False

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.content == b""

        admin_sgp.get_users.assert_called_once_with(
            query={
                "username": _LOGIN_SGP,
                "exact": True,
            },
        )
        admin_sgp.update_user.assert_called_once_with(
            user_id="conta-1",
            payload=payload,
        )
        admin_sgp.get_user.assert_not_called()
        admin_sgp.send_verify_email.assert_not_called()

    def test_nao_valida_formato_do_email(
        self,
        cliente: APIClient,
        admin_sgp: MagicMock,
    ) -> None:
        """Não aplica validação de formato inexistente no legado."""
        resposta = cliente.post(
            reverse(_ROTA_ALTERAR_EMAIL_SGP),
            {
                "Usuario": _LOGIN_SGP,
                "Email": "email-sem-formato",
            },
            format="multipart",
        )

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.content == b""

        admin_sgp.update_user.assert_called_once_with(
            user_id="conta-1",
            payload={
                "email": "email-sem-formato",
                "emailVerified": False,
            },
        )

    @pytest.mark.parametrize(
        ("dados", "campos"),
        [
            ({}, ["Usuario", "Email"]),
            (
                {"Email": _EMAIL_NOVO_SGP},
                ["Usuario"],
            ),
            (
                {"Usuario": _LOGIN_SGP},
                ["Email"],
            ),
            (
                {"Usuario": "", "Email": _EMAIL_NOVO_SGP},
                ["Usuario"],
            ),
            (
                {"Usuario": "   ", "Email": _EMAIL_NOVO_SGP},
                ["Usuario"],
            ),
            (
                {"Usuario": _LOGIN_SGP, "Email": ""},
                ["Email"],
            ),
            (
                {"Usuario": _LOGIN_SGP, "Email": "   "},
                ["Email"],
            ),
            (
                {"login": _LOGIN_SGP, "Email": _EMAIL_NOVO_SGP},
                ["Usuario"],
            ),
        ],
    )
    def test_campos_obrigatorios(
        self,
        cliente: APIClient,
        admin_sgp: MagicMock,
        dados: dict[str, str],
        campos: list[str],
    ) -> None:
        """Rejeita os parâmetros obrigatórios ausentes ou vazios."""
        mensagens = {
            "Usuario": "É necessario informar o usuário",
            "Email": "É necessario informar o novo e-mail",
        }

        resposta = cliente.post(
            reverse(_ROTA_ALTERAR_EMAIL_SGP),
            dados,
            format="multipart",
        )

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert resposta.json() == {
            campo: [mensagens[campo]] for campo in campos
        }

        admin_sgp.get_users.assert_not_called()
        admin_sgp.update_user.assert_not_called()

    @pytest.mark.parametrize(
        ("erro", "codigo_esperado"),
        [
            (KeycloakPutError(response_code=400), 400),
            (KeycloakPutError(response_code=404), 200),
            (KeycloakPutError(response_code=409), 400),
            (KeycloakPutError(response_code=503), 400),
            (KeycloakPutError(response_code=504), 400),
            (KeycloakError("Falha de comunicação"), 400),
            (OSError("Falha de conexão"), 400),
            (TimeoutError("Tempo limite excedido"), 400),
        ],
    )
    def test_falha_na_alteracao(
        self,
        cliente: APIClient,
        admin_sgp: MagicMock,
        erro: Exception,
        codigo_esperado: int,
    ) -> None:
        """Converte falhas de alteração para o contrato legado."""
        admin_sgp.update_user.side_effect = erro

        resposta = cliente.post(
            reverse(_ROTA_ALTERAR_EMAIL_SGP),
            _DADOS_ALTERAR_EMAIL_SGP,
            format="multipart",
        )

        assert resposta.status_code == codigo_esperado

        if codigo_esperado == status.HTTP_400_BAD_REQUEST:
            assert resposta.json() == _ERRO_GERAL
        else:
            assert resposta.content == b""

        admin_sgp.update_user.assert_called_once()
        admin_sgp.send_verify_email.assert_not_called()


class TestUsuarioExisteCoreSSOView:
    """Valida a consulta de existência conforme o contrato legado."""

    @pytest.mark.parametrize("ativo", [True, False])
    @pytest.mark.parametrize(
        "login",
        ["1234567", "01234567890"],
    )
    def test_usuario_existente(
        self,
        cliente: APIClient,
        admin_sgp: MagicMock,
        ativo: bool,
        login: str,
    ) -> None:
        """Retorna sucesso para contas ativas e inativas."""
        admin_sgp.get_users.return_value[0].update(
            {
                "username": login,
                "enabled": ativo,
            }
        )

        resposta = cliente.post(
            reverse(_ROTA_USUARIO_EXISTE_SGP),
            {"usuario": login},
            format="multipart",
        )

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.content == b""

        admin_sgp.get_users.assert_called_once_with(
            query={
                "username": login,
                "exact": True,
            },
        )
        admin_sgp.update_user.assert_not_called()

    @pytest.mark.parametrize(
        "dados",
        [
            {},
            {"usuario": ""},
            {"usuario": "   "},
            {"login": _LOGIN_SGP},
        ],
    )
    def test_usuario_obrigatorio(
        self,
        cliente: APIClient,
        admin_sgp: MagicMock,
        dados: dict[str, str],
    ) -> None:
        """Retorna a mensagem legada quando o login for inválido."""
        resposta = cliente.post(
            reverse(_ROTA_USUARIO_EXISTE_SGP),
            dados,
            format="multipart",
        )

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert resposta.json() == "O usuário é obrigatorio"

        admin_sgp.get_users.assert_not_called()
        admin_sgp.update_user.assert_not_called()


@pytest.mark.parametrize(
    ("rota", "dados", "codigo_esperado"),
    [
        (
            _ROTA_ALTERAR_EMAIL_SGP,
            _DADOS_ALTERAR_EMAIL_SGP,
            200,
        ),
        (
            _ROTA_USUARIO_EXISTE_SGP,
            {"usuario": _LOGIN_SGP},
            404,
        ),
    ],
)
@pytest.mark.parametrize(
    "usuarios",
    [
        [],
        [
            {
                "id": "outra-conta",
                "username": "12345678",
            }
        ],
    ],
)
def test_endpoints_sgp_usuario_inexistente(
    cliente: APIClient,
    admin_sgp: MagicMock,
    rota: str,
    dados: dict[str, str],
    codigo_esperado: int,
    usuarios: list[dict[str, str]],
) -> None:
    """Retorna o status legado quando não houver login correspondente."""
    admin_sgp.get_users.return_value = usuarios

    resposta = cliente.post(
        reverse(rota),
        dados,
        format="multipart",
    )

    assert resposta.status_code == codigo_esperado
    assert resposta.content == b""

    admin_sgp.get_users.assert_called_once_with(
        query={
            "username": _LOGIN_SGP,
            "exact": True,
        },
    )
    admin_sgp.update_user.assert_not_called()


@pytest.mark.parametrize(
    ("rota", "dados"),
    [
        (
            _ROTA_ALTERAR_EMAIL_SGP,
            _DADOS_ALTERAR_EMAIL_SGP,
        ),
        (
            _ROTA_USUARIO_EXISTE_SGP,
            {"usuario": _LOGIN_SGP},
        ),
    ],
)
@pytest.mark.parametrize(
    "erro",
    [
        KeycloakError("Falha interna", response_code=503),
        TimeoutError("Tempo limite excedido"),
    ],
)
def test_endpoints_sgp_falha_na_consulta(
    cliente: APIClient,
    admin_sgp: MagicMock,
    rota: str,
    dados: dict[str, str],
    erro: Exception,
) -> None:
    """Não interpreta indisponibilidade como usuário inexistente."""
    admin_sgp.get_users.side_effect = erro

    resposta = cliente.post(
        reverse(rota),
        dados,
        format="multipart",
    )

    assert resposta.status_code == status.HTTP_400_BAD_REQUEST
    assert resposta.json() == _ERRO_GERAL

    admin_sgp.get_users.assert_called_once()
    admin_sgp.update_user.assert_not_called()


@pytest.mark.parametrize(
    ("rota", "dados"),
    [
        (
            _ROTA_ALTERAR_EMAIL_SGP,
            {
                "usuario": _LOGIN_SGP,
                "email": _EMAIL_NOVO_SGP,
            },
        ),
        (
            _ROTA_USUARIO_EXISTE_SGP,
            {"Usuario": _LOGIN_SGP},
        ),
    ],
)
def test_endpoints_sgp_recebem_formulario_urlencoded(
    cliente: APIClient,
    admin_sgp: MagicMock,
    rota: str,
    dados: dict[str, str],
) -> None:
    """Aceita formulário sem diferenciar a caixa dos campos."""
    resposta = cliente.post(
        reverse(rota),
        data=urlencode(dados),
        content_type="application/x-www-form-urlencoded",
    )

    assert resposta.status_code == status.HTTP_200_OK
    assert resposta.content == b""

    admin_sgp.get_users.assert_called_once_with(
        query={
            "username": _LOGIN_SGP,
            "exact": True,
        },
    )

    if rota == _ROTA_ALTERAR_EMAIL_SGP:
        admin_sgp.update_user.assert_called_once_with(
            user_id="conta-1",
            payload={
                "email": _EMAIL_NOVO_SGP,
                "emailVerified": False,
            },
        )
    else:
        admin_sgp.update_user.assert_not_called()


class TestAtribuirPerfilCJView:
    """Valida o contrato HTTP da atribuição do perfil Professor CJ."""

    @pytest.mark.parametrize(
        "content_type",
        [
            "application/json",
            "application/json-patch+json",
        ],
    )
    def test_atribui_perfil_com_sucesso(
        self,
        cliente: APIClient,
        content_type: str,
    ) -> None:
        """Retorna HTTP 200 sem corpo após a atribuição."""
        with patch(_SERVICO_ATRIBUICAO_CJ) as servico:
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-atribuir-perfil-cj"),
                data=json.dumps(_ID_USUARIO_CJ),
                content_type=content_type,
            )

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.content == b""

        servico.assert_called_once_with(UUID(_ID_USUARIO_CJ))

    @pytest.mark.parametrize(
        ("usuario_id", "mensagem"),
        [
            (str(UUID(int=0)), _ERRO_SQL),
            ("", "È obrigatorio informar o id do usuário"),
            ("   ", "È obrigatorio informar o id do usuário"),
            (None, "È obrigatorio informar o id do usuário"),
            ("guid-invalido", _ERRO_GERAL),
            ({"usuarioId": _ID_USUARIO_CJ}, _ERRO_GERAL),
        ],
    )
    def test_identificador_invalido(
        self,
        cliente: APIClient,
        usuario_id: object,
        mensagem: str,
    ) -> None:
        """Preserva as mensagens de validação do endpoint."""
        with patch(_SERVICO_ATRIBUICAO_CJ) as servico:
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-atribuir-perfil-cj"),
                data=json.dumps(usuario_id),
                content_type="application/json",
            )

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert resposta.json() == mensagem

        servico.assert_not_called()

    def test_usuario_nao_encontrado(
        self,
        cliente: APIClient,
    ) -> None:
        """Retorna a mensagem esperada para identificador inexistente."""
        with patch(
            _SERVICO_ATRIBUICAO_CJ,
            side_effect=ContaNaoEncontradaError,
        ):
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-atribuir-perfil-cj"),
                data=json.dumps(_ID_USUARIO_CJ),
                content_type="application/json",
            )

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert resposta.json() == _ERRO_SQL

    def test_falha_inesperada(
        self,
        cliente: APIClient,
    ) -> None:
        """Retorna a mensagem geral quando a integração falhar."""
        with patch(
            _SERVICO_ATRIBUICAO_CJ,
            side_effect=RuntimeError,
        ):
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-atribuir-perfil-cj"),
                data=json.dumps(_ID_USUARIO_CJ),
                content_type="application/json",
            )

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert resposta.json() == _ERRO_GERAL

    def test_api_key_ausente(
        self,
        cliente: APIClient,
    ) -> None:
        """Impede a atribuição sem autenticação."""
        cliente.credentials()

        with patch(_SERVICO_ATRIBUICAO_CJ) as servico:
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-atribuir-perfil-cj"),
                data=json.dumps(_ID_USUARIO_CJ),
                content_type="application/json",
            )

        assert resposta.status_code == status.HTTP_401_UNAUTHORIZED

        servico.assert_not_called()

    def test_json_malformado(
        self,
        cliente: APIClient,
    ) -> None:
        """Rejeita um corpo JSON malformado antes da atribuição."""
        with patch(_SERVICO_ATRIBUICAO_CJ) as servico:
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-atribuir-perfil-cj"),
                data=_ID_USUARIO_CJ,
                content_type="application/json",
            )

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST

        servico.assert_not_called()

    def test_schema_recebe_string_json(self) -> None:
        """Documenta o corpo da requisição como uma string JSON."""
        schema = SchemaGenerator().get_schema(
            request=None,
            public=True,
        )

        assert schema is not None

        operacao = schema["paths"][
            "/identidade-gateway/api/v1/eol-autenticacao-sgp/"
            "AtribuirPerfilCJ"
        ]["post"]

        entrada = operacao["requestBody"]["content"]["application/json"]

        assert entrada["schema"]["type"] == "string"
        assert "200" in operacao["responses"]
        assert "400" in operacao["responses"]
        assert "401" in operacao["responses"]


class TestRemoverPerfilCJView:
    """Valida o contrato HTTP da remoção do perfil Professor CJ."""

    @pytest.mark.parametrize(
        "usuario_id",
        [
            _ID_USUARIO_CJ,
            _ID_USUARIO_CJ.upper(),
            str(UUID(int=0)),
        ],
    )
    @pytest.mark.parametrize(
        "content_type",
        [
            "application/json",
            "application/json-patch+json",
        ],
    )
    def test_remove_perfil_com_sucesso(
        self,
        cliente: APIClient,
        usuario_id: str,
        content_type: str,
    ) -> None:
        """Retorna HTTP 200 sem corpo após concluir a operação."""
        with patch(_SERVICO_REMOCAO_CJ) as servico:
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-remover-perfil-cj"),
                data=json.dumps(usuario_id),
                content_type=content_type,
            )

        assert resposta.status_code == status.HTTP_200_OK
        assert resposta.content == b""

        servico.assert_called_once_with(UUID(usuario_id))

    @pytest.mark.parametrize(
        ("usuario_id", "mensagem"),
        [
            ("", "È obrigatorio informar o id do usuário"),
            ("   ", "È obrigatorio informar o id do usuário"),
            (None, "È obrigatorio informar o id do usuário"),
            ("guid-invalido", _ERRO_GERAL),
            ({"usuarioId": _ID_USUARIO_CJ}, _ERRO_GERAL),
        ],
    )
    def test_identificador_invalido(
        self,
        cliente: APIClient,
        usuario_id: object,
        mensagem: str,
    ) -> None:
        """Preserva as mensagens de validação do endpoint."""
        with patch(_SERVICO_REMOCAO_CJ) as servico:
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-remover-perfil-cj"),
                data=json.dumps(usuario_id),
                content_type="application/json",
            )

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert resposta.json() == mensagem

        servico.assert_not_called()

    def test_falha_inesperada(
        self,
        cliente: APIClient,
    ) -> None:
        """Retorna a mensagem geral quando a integração falhar."""
        with patch(
            _SERVICO_REMOCAO_CJ,
            side_effect=RuntimeError,
        ):
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-remover-perfil-cj"),
                data=json.dumps(_ID_USUARIO_CJ),
                content_type="application/json",
            )

        assert resposta.status_code == status.HTTP_400_BAD_REQUEST
        assert resposta.json() == _ERRO_GERAL

    def test_api_key_ausente(
        self,
        cliente: APIClient,
    ) -> None:
        """Impede a remoção sem autenticação."""
        cliente.credentials()

        with patch(_SERVICO_REMOCAO_CJ) as servico:
            resposta = cliente.post(
                reverse("eol-autenticacao-sgp-remover-perfil-cj"),
                data=json.dumps(_ID_USUARIO_CJ),
                content_type="application/json",
            )

        assert resposta.status_code == status.HTTP_401_UNAUTHORIZED

        servico.assert_not_called()
