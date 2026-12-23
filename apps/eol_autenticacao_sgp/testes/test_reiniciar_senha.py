"""Testes do reinício de senha SGP (serviço e view)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.eol_autenticacao.services.clientes import DadosUsuarioEol
from apps.eol_autenticacao_sgp.constants import (
    MENSAGEM_USUARIO_NAO_ENCONTRADO_SGP,
    CodigoReiniciarSenhaSGP,
)
from apps.eol_autenticacao_sgp.services import autenticacao_sgp as services
from apps.provedores.contratos import UsuarioIdentidadeCompatibilidade
from apps.provedores.excecoes import (
    ContaNaoEncontradaError,
    ProvedorIndisponivelError,
)

_SUCESSO = CodigoReiniciarSenhaSGP.SUCESSO
_NAO_ENCONTRADO = CodigoReiniciarSenhaSGP.USUARIO_NAO_ENCONTRADO
_ERRO_GERAL = (
    "Houve um comportamento inesperado do sistema. "
    "Por favor, contate a SME."
)


def _conta(**alteracoes: Any) -> UsuarioIdentidadeCompatibilidade:
    dados: dict[str, Any] = {
        "id": "conta-1",
        "login": "1234567",
        "nome": "Maria Silva",
        "email": None,
        "ativo": True,
        "rf": "1234567",
        "cpf": "00123456789",
    }
    dados.update(alteracoes)
    return UsuarioIdentidadeCompatibilidade(**dados)


@pytest.fixture(autouse=True)
def formato_senha_padrao(settings: Any) -> None:
    """Fixa o formato da senha padrão, sem depender do .env local."""
    settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO = "Padrao{sufixo_login}"


@pytest.fixture
def provedor() -> Iterator[MagicMock]:
    """Isola o provedor de identidade usado pelo serviço."""
    with patch.object(services, "obter_provedor_identidade") as obter:
        obter.return_value.buscar_usuario_compatibilidade.return_value = (
            _conta()
        )
        yield obter.return_value


class TestPreparaSenhaPadraoSgp:
    """Cobre a função prepara_senha_padrao_sgp."""

    @pytest.mark.parametrize(
        ("identificador", "esperado"),
        [
            ("1234567", "Padrao4567"),
            ("00123456789", "Padrao6789"),
            ("1234", "Padrao1234"),
            ("12", "Padrao0012"),
            ("", "Padrao0000"),
        ],
    )
    def test_usa_sufixo_de_quatro_caracteres(
        self, identificador: str, esperado: str
    ) -> None:
        """Usa os quatro últimos caracteres, completando com zeros."""
        assert services.prepara_senha_padrao_sgp(identificador) == esperado

    @pytest.mark.parametrize(
        "formato",
        [
            None,
            "",
            "Padrao",
            "Padrao{outro}",
            "Padrao{sufixo_login}{sufixo_login}",
            "Padrao{sufixo_login:>8}",
            "Padrao{sufixo_login!r}",
            "Padrao{sufixo_login",
        ],
    )
    def test_formato_invalido_gera_erro_de_integracao(
        self, settings: Any, formato: str | None
    ) -> None:
        """Rejeita formato ausente ou diferente de um único sufixo_login."""
        settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO = formato

        with pytest.raises(services.DadosAcessoSGPError):
            services.prepara_senha_padrao_sgp("1234567")


class TestReiniciarSenhaUsuario:
    """Cobre o serviço reiniciar_senha_usuario."""

    def test_reinicia_com_senha_padrao_sem_troca_obrigatoria(
        self, provedor: MagicMock
    ) -> None:
        """Limpa o histórico e define a senha padrão sem troca obrigatória."""
        retorno = services.reiniciar_senha_usuario("123.4567")

        assert retorno == services.DadosRetornoReiniciarSenhaSGP(
            codigo=_SUCESSO, mensagem="1234567"
        )
        provedor.ativar_usuario.assert_not_called()
        provedor.buscar_usuario_compatibilidade.assert_called_once_with(
            "1234567"
        )
        provedor.limpar_historico_senhas_por_usuario.assert_called_once_with(
            "conta-1"
        )
        provedor.reiniciar_senha.assert_called_once_with(
            provedor.buscar_usuario_compatibilidade.return_value,
            "Padrao4567",
            False,
        )

    def test_login_cpf_nao_devolve_rf(self, provedor: MagicMock) -> None:
        """Login com CPF reinicia a senha, mas não devolve o RF."""
        retorno = services.reiniciar_senha_usuario("001.234.567-89")

        assert retorno == services.DadosRetornoReiniciarSenhaSGP(
            codigo=_SUCESSO, mensagem=None
        )
        provedor.buscar_usuario_compatibilidade.assert_called_once_with(
            "00123456789"
        )
        provedor.reiniciar_senha.assert_called_once()

    def test_conta_inativa_e_ativada_antes_do_reinicio(
        self, provedor: MagicMock
    ) -> None:
        """Conta inativa é ativada antes de limpar o histórico e reiniciar."""
        provedor.buscar_usuario_compatibilidade.return_value = _conta(
            ativo=False
        )
        ordem = MagicMock()
        ordem.attach_mock(provedor.ativar_usuario, "ativar")
        ordem.attach_mock(
            provedor.limpar_historico_senhas_por_usuario, "limpar"
        )
        ordem.attach_mock(provedor.reiniciar_senha, "reiniciar")

        retorno = services.reiniciar_senha_usuario("1234567")

        assert retorno.codigo == _SUCESSO
        assert [c[0] for c in ordem.mock_calls] == [
            "ativar",
            "limpar",
            "reiniciar",
        ]
        provedor.ativar_usuario.assert_called_once_with("conta-1")

    @pytest.mark.parametrize(
        ("falha", "codigo"),
        [
            (ContaNaoEncontradaError, "usuario_nao_encontrado"),
            (ProvedorIndisponivelError, "integracao"),
        ],
    )
    def test_falha_ao_ativar_conta_e_traduzida(
        self, falha: type[Exception], codigo: str, provedor: MagicMock
    ) -> None:
        """Falha ao ativar a conta interrompe o reinício e é traduzida."""
        provedor.buscar_usuario_compatibilidade.return_value = _conta(
            ativo=False
        )
        provedor.ativar_usuario.side_effect = falha

        with pytest.raises(services.DadosAcessoSGPError) as erro:
            services.reiniciar_senha_usuario("1234567")

        assert erro.value.args == (codigo,)
        provedor.reiniciar_senha.assert_not_called()

    @pytest.mark.parametrize("login", ["", "abc", "  "])
    def test_login_sem_digitos_e_invalido(
        self, login: str, provedor: MagicMock
    ) -> None:
        """Login sem dígitos é rejeitado antes de consultar o provedor."""
        with pytest.raises(services.DadosAcessoSGPError) as erro:
            services.reiniciar_senha_usuario(login)

        assert erro.value.args == ("parametro_invalido",)
        provedor.buscar_usuario_compatibilidade.assert_not_called()

    @pytest.mark.parametrize("campo", ["rf", "cpf", "nome"])
    def test_conta_incompleta_e_erro_de_integracao(
        self, campo: str, provedor: MagicMock
    ) -> None:
        """Conta sem RF, CPF ou nome é tratada como erro de integração."""
        provedor.buscar_usuario_compatibilidade.return_value = _conta(
            **{campo: None}
        )

        with pytest.raises(services.DadosAcessoSGPError) as erro:
            services.reiniciar_senha_usuario("1234567")

        assert erro.value.args == ("integracao",)
        provedor.reiniciar_senha.assert_not_called()

    @pytest.mark.parametrize(
        ("falha", "codigo"),
        [
            (ContaNaoEncontradaError, "usuario_nao_encontrado"),
            (ProvedorIndisponivelError, "integracao"),
        ],
    )
    def test_falhas_do_provedor_sao_traduzidas(
        self, falha: type[Exception], codigo: str, provedor: MagicMock
    ) -> None:
        """Falhas do provedor são traduzidas para códigos do contrato SGP."""
        provedor.reiniciar_senha.side_effect = falha

        with pytest.raises(services.DadosAcessoSGPError) as erro:
            services.reiniciar_senha_usuario("1234567")

        assert erro.value.args == (codigo,)

    def test_conta_ausente_cria_acesso_a_partir_do_eol(
        self, provedor: MagicMock
    ) -> None:
        """Conta ausente no provedor aciona a criação a partir do EOL."""
        provedor.buscar_usuario_compatibilidade.return_value = None
        esperado = services.DadosRetornoReiniciarSenhaSGP(
            codigo=_SUCESSO, mensagem="1234567"
        )

        with patch.object(
            services,
            "obter_usuario_eol_e_cria_acesso_senha_temporaria",
            return_value=esperado,
        ) as criar:
            retorno = services.reiniciar_senha_usuario("1234567")

        assert retorno is esperado
        criar.assert_called_once_with("1234567", False)
        provedor.reiniciar_senha.assert_not_called()


class TestCriarAcessoPeloEol:
    """Cobre a criação de conta a partir dos dados do EOL."""

    def test_consulta_por_cpf_quando_tem_onze_digitos(self) -> None:
        """Login com 11 dígitos consulta o EOL por CPF."""
        usuario = DadosUsuarioEol(
            rf="1234567", cpf="00123456789", nome="Maria Silva"
        )
        with (
            patch.object(
                services, "obter_usuario_eol", return_value=usuario
            ) as consultar,
            patch.object(services, "criar_usuario_senha_temporaria") as criar,
        ):
            retorno = (
                services.obter_usuario_eol_e_cria_acesso_senha_temporaria(
                    "00123456789", False
                )
            )

        assert retorno == services.DadosRetornoReiniciarSenhaSGP(
            codigo=_SUCESSO, mensagem=None
        )
        consultar.assert_called_once_with("00123456789", por_cpf=True)
        criar.assert_called_once_with(
            login="1234567",
            senha="Padrao4567",
            nome="Maria Silva",
            email=None,
            rf="1234567",
            cpf="00123456789",
            com_senha_temporaria=False,
        )

    def test_consulta_por_rf_com_senha_temporaria_por_padrao(self) -> None:
        """Login com RF consulta o EOL por RF; senha temporária por padrão."""
        usuario = DadosUsuarioEol(
            rf="1234567", cpf="00123456789", nome="Maria Silva"
        )
        with (
            patch.object(
                services, "obter_usuario_eol", return_value=usuario
            ) as consultar,
            patch.object(services, "criar_usuario_senha_temporaria") as criar,
        ):
            retorno = (
                services.obter_usuario_eol_e_cria_acesso_senha_temporaria(
                    "1234567"
                )
            )

        assert retorno.mensagem == "1234567"
        consultar.assert_called_once_with("1234567", por_cpf=False)
        assert criar.call_args.kwargs["com_senha_temporaria"] is True

    def test_usuario_inexistente_no_eol(self) -> None:
        """Usuário inexistente no EOL devolve o código de não encontrado."""
        with (
            patch.object(services, "obter_usuario_eol", return_value=None),
            patch.object(services, "criar_usuario_senha_temporaria") as criar,
        ):
            retorno = (
                services.obter_usuario_eol_e_cria_acesso_senha_temporaria(
                    "1234567"
                )
            )

        assert retorno == services.DadosRetornoReiniciarSenhaSGP(
            codigo=_NAO_ENCONTRADO,
            mensagem=MENSAGEM_USUARIO_NAO_ENCONTRADO_SGP,
        )
        criar.assert_not_called()

    @pytest.mark.parametrize("campo", ["rf", "cpf", "nome"])
    def test_dados_incompletos_no_eol(self, campo: str) -> None:
        """Dados incompletos no EOL impedem a criação da conta."""
        dados: dict[str, str | None] = {
            "rf": "1234567",
            "cpf": "00123456789",
            "nome": "Maria",
        }
        dados[campo] = None
        with (
            patch.object(
                services,
                "obter_usuario_eol",
                return_value=DadosUsuarioEol(**dados),
            ),
            patch.object(services, "criar_usuario_senha_temporaria") as criar,
            pytest.raises(services.DadosAcessoSGPError) as erro,
        ):
            services.obter_usuario_eol_e_cria_acesso_senha_temporaria(
                "1234567"
            )

        assert erro.value.args == ("integracao",)
        criar.assert_not_called()


class TestCriarUsuarioSenhaTemporaria:
    """Cobre a criação da conta no provedor."""

    def _chamar(self) -> None:
        services.criar_usuario_senha_temporaria(
            login="1234567",
            senha="Padrao4567",
            nome="Maria Silva",
            email=None,
            rf="1234567",
            cpf="00123456789",
        )

    def test_cria_conta_ativa(self, provedor: MagicMock) -> None:
        """Cria a conta no provedor com os dados informados."""
        provedor.criar_usuario.return_value = _conta()

        self._chamar()

        provedor.criar_usuario.assert_called_once_with(
            login="1234567",
            senha="Padrao4567",
            nome="Maria Silva",
            email=None,
            rf="1234567",
            cpf="00123456789",
            com_senha_temporaria=True,
        )

    def test_falha_do_provedor_vira_erro_de_integracao(
        self, provedor: MagicMock
    ) -> None:
        """Falha do provedor na criação vira erro de integração."""
        provedor.criar_usuario.side_effect = ProvedorIndisponivelError

        with pytest.raises(services.DadosAcessoSGPError) as erro:
            self._chamar()

        assert erro.value.args == ("integracao",)


@pytest.fixture
def cliente(settings: Any) -> APIClient:
    """Cliente autenticado pela API Key do gateway."""
    settings.API_KEY = "chave-teste"
    settings.API_KEY_HEADER = "X-API-Key"
    api = APIClient()
    api.credentials(HTTP_X_API_KEY="chave-teste")
    return api


_SERVICO_VIEW = "apps.eol_autenticacao_sgp.api.views.reiniciar_senha_usuario"
_ROTA = "eol-autenticacao-sgp-reiniciar-senha"


class TestReiniciarSenhaView:
    """Cobre o endpoint ReiniciarSenha."""

    def test_sucesso_retorna_200(self, cliente: APIClient) -> None:
        """Retorna 200 com o RF em codigoRf."""
        with patch(
            _SERVICO_VIEW,
            return_value=services.DadosRetornoReiniciarSenhaSGP(
                codigo=_SUCESSO, mensagem="1234567"
            ),
        ) as servico:
            resposta = cliente.post(reverse(_ROTA), {"login": "1234567"})

        assert resposta.status_code == 200
        assert resposta.json() == {"codigoRf": "1234567"}
        servico.assert_called_once_with(login="1234567")

    def test_login_cpf_retorna_codigo_rf_nulo(
        self, cliente: APIClient
    ) -> None:
        """Login com CPF retorna 200 com codigoRf nulo."""
        with patch(
            _SERVICO_VIEW,
            return_value=services.DadosRetornoReiniciarSenhaSGP(
                codigo=_SUCESSO, mensagem=None
            ),
        ):
            resposta = cliente.post(reverse(_ROTA), {"login": "00123456789"})

        assert resposta.status_code == 200
        assert resposta.json() == {"codigoRf": None}

    def test_chaves_do_formulario_sao_normalizadas(
        self, cliente: APIClient
    ) -> None:
        """Chaves do formulário são normalizadas para minúsculas."""
        with patch(
            _SERVICO_VIEW,
            return_value=services.DadosRetornoReiniciarSenhaSGP(
                codigo=_SUCESSO, mensagem="1234567"
            ),
        ) as servico:
            resposta = cliente.post(reverse(_ROTA), {"Login": "1234567"})

        assert resposta.status_code == 200
        servico.assert_called_once_with(login="1234567")

    def test_usuario_nao_encontrado_retorna_404(
        self, cliente: APIClient
    ) -> None:
        """Usuário inexistente no EOL retorna 404 com a mensagem do SGP."""
        with patch(
            _SERVICO_VIEW,
            return_value=services.DadosRetornoReiniciarSenhaSGP(
                codigo=_NAO_ENCONTRADO,
                mensagem=MENSAGEM_USUARIO_NAO_ENCONTRADO_SGP,
            ),
        ):
            resposta = cliente.post(reverse(_ROTA), {"login": "1234567"})

        assert resposta.status_code == 404
        assert resposta.json() == MENSAGEM_USUARIO_NAO_ENCONTRADO_SGP

    def test_login_ausente_e_rejeitado(self, cliente: APIClient) -> None:
        """Rejeita a requisição sem login, sem chamar o serviço."""
        with patch(_SERVICO_VIEW) as servico:
            resposta = cliente.post(reverse(_ROTA), {})

        assert resposta.status_code == 400
        servico.assert_not_called()

    def test_falha_do_servico_retorna_erro_geral(
        self, cliente: APIClient
    ) -> None:
        """Falha inesperada do serviço retorna 400 com a mensagem geral."""
        with patch(_SERVICO_VIEW, side_effect=RuntimeError("falha")):
            resposta = cliente.post(reverse(_ROTA), {"login": "1234567"})

        assert resposta.status_code == 400
        assert json.loads(resposta.content) == _ERRO_GERAL

    def test_exige_api_key(self, cliente: APIClient) -> None:
        """Rejeita requisições com API Key inválida."""
        cliente.credentials(HTTP_X_API_KEY="invalida")

        with patch(_SERVICO_VIEW) as servico:
            resposta = cliente.post(reverse(_ROTA), {"login": "1234567"})

        assert resposta.status_code == 401
        servico.assert_not_called()
