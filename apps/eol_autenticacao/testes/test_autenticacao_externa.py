"""Testes unitários da autenticação externa e integrações do Gateway."""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import httpx
import pytest
from django.test import override_settings
from keycloak.exceptions import KeycloakPostError

from apps.autenticacao import keycloak_admin
from apps.eol_autenticacao.services import autenticao_externa as servico

_ID_CORESSO = "11111111-2222-4333-8444-555555555555"
_ID_KC = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
_ID_GRUPO = "22222222-3333-4444-8555-666666666666"

_FUNCIONAIS = {
    "cargos": [{"codigo": 1, "nome": "Professor"}],
    "cargosSobrePosto": [],
    "unidadesLotacao": [
        {"codigo": "123", "nomeUnidade": "EMEF Exemplo"},
    ],
    "unidadeExercicio": None,
}

_AUTENTICADO = {
    "autenticado": True,
    "kc_user_id": _ID_KC,
    "id_coresso": _ID_CORESSO,
    "nome": "Maria Silva",
    "cpf": "00123456789",
    "email": "maria@example.com",
    "ativo": True,
}


def _cliente_sistema(
    *,
    client_id: str = "sgp-prod",
    sistema: str = "42",
) -> dict:
    """Simula um client Keycloak com metadados CoreSSO.

    Args:
        client_id: Identificador público do client.
        sistema: Código CoreSSO associado ao client.

    Returns:
        Representação de client utilizada pelos testes.
    """
    return {
        "id": "client-uuid",
        "clientId": client_id,
        "attributes": {"coresso_sis_id": sistema},
    }


def _role_coresso(
    *,
    grupo: str = _ID_GRUPO,
    sistema: str = "42",
) -> dict:
    """Simula uma role provisionada pelo ETL.

    Args:
        grupo: UUID de grupo existente no CoreSSO.
        sistema: Código de sistema do grupo.

    Returns:
        Representação da role com seus metadados.
    """
    return {
        "name": "professor",
        "attributes": {
            "coresso_gru_id": [grupo],
            "coresso_sis_id": [sistema],
        },
    }


class TestAtributoCoresso:
    """Testa o acesso aos atributos multivalorados do Keycloak."""

    @pytest.mark.parametrize(
        ("atributos", "esperado"),
        [
            ({"id_coresso": [_ID_CORESSO]}, _ID_CORESSO),
            ({"id_coresso": _ID_CORESSO}, _ID_CORESSO),
            ({"id_coresso": []}, None),
            ({"id_coresso": None}, None),
            ({}, None),
        ],
    )
    def test_normaliza_atributo(
        self,
        atributos: dict,
        esperado: str | None,
    ) -> None:
        """Extrai o primeiro valor sem inventar identificadores.

        Args:
            atributos: Atributos simulados da conta.
            esperado: Valor normalizado esperado.
        """
        assert (
            servico._atributo_coresso({"attributes": atributos}, "id_coresso")
            == esperado
        )


class TestObterGrupoIdCoresso:
    """Testa a recuperação de GUIDs das roles do Keycloak."""

    def test_role_com_metadados_retorna_guid(self) -> None:
        """Retorna o GUID do CoreSSO sem consulta complementar."""
        admin = MagicMock()

        resultado = servico._obter_grupo_id_coresso(
            admin, "client-uuid", _role_coresso(), 42
        )

        assert resultado == _ID_GRUPO
        admin.get_client_role.assert_not_called()

    def test_busca_atributos_da_role_quando_nao_vierem(self) -> None:
        """Busca a representação completa da role quando necessário."""
        admin = MagicMock()
        admin.get_client_role.return_value = _role_coresso()

        resultado = servico._obter_grupo_id_coresso(
            admin, "client-uuid", {"name": "professor"}, 42
        )

        assert resultado == _ID_GRUPO
        admin.get_client_role.assert_called_once_with(
            "client-uuid", "professor"
        )

    def test_ignora_role_sem_vinculo_coresso(self) -> None:
        """Ignora roles externas sem metadados CoreSSO."""
        admin = MagicMock()
        admin.get_client_role.return_value = {
            "name": "visualizador",
            "description": "Criado manualmente",
        }

        resultado = servico._obter_grupo_id_coresso(
            admin, "client-uuid", {"name": "visualizador"}, 42
        )

        assert resultado is None

    @pytest.mark.parametrize(
        ("role", "mensagem"),
        [
            (
                _role_coresso(sistema="99"),
                "Role vinculada a outro sistema CoreSSO.",
            ),
            (
                _role_coresso(grupo="invalido"),
                "Role com GUID CoreSSO inválido.",
            ),
        ],
    )
    def test_rejeita_metadados_inconsistentes(
        self,
        role: dict,
        mensagem: str,
    ) -> None:
        """Rejeita roles de outro sistema ou com GUID inválido.

        Args:
            role: Role com metadados inconsistentes.
            mensagem: Motivo esperado da rejeição.
        """
        admin = MagicMock()

        with pytest.raises(
            servico.ConsultaKeycloakExternaError,
            match=mensagem.replace(".", r"\."),
        ):
            servico._obter_grupo_id_coresso(admin, "client-uuid", role, 42)

    def test_role_coresso_sem_atributo_retorna_erro(self) -> None:
        """Recusa role identificada como CoreSSO sem seu GUID."""
        admin = MagicMock()
        admin.get_client_role.return_value = {
            "name": "professor",
            "description": "Professor (CoreSSO gru_id=123)",
        }

        with pytest.raises(
            servico.ConsultaKeycloakExternaError,
            match="Role CoreSSO sem o atributo",
        ):
            servico._obter_grupo_id_coresso(
                admin, "client-uuid", {"name": "professor"}, 42
            )


class TestObterPerfisCoresso:
    """Testa a seleção de perfis por sistema e ambiente."""

    def test_sistema_nao_encontrado_retorna_lista_vazia(self) -> None:
        """Permite autenticação sem client para o sistema."""
        admin = MagicMock()
        admin.get_clients.return_value = [_cliente_sistema(sistema="88")]

        perfis = servico._obter_perfis_coresso(admin, _ID_KC, 42)

        assert perfis == []
        admin.get_client_roles_of_user.assert_not_called()

    @override_settings(KEYCLOAK_SUFIXO_CLIENT="prod")
    def test_retorna_somente_guid_do_sistema_correto(self) -> None:
        """Consulta roles do client de ambiente selecionado."""
        admin = MagicMock()
        admin.get_clients.return_value = [
            _cliente_sistema(client_id="sgp-prod"),
            _cliente_sistema(client_id="outro-prod", sistema="99"),
        ]
        admin.get_client_roles_of_user.return_value = [
            _role_coresso(),
            {"name": "sem-vinculo"},
        ]
        admin.get_client_role.return_value = {
            "name": "sem-vinculo",
            "description": "Role externa",
        }

        perfis = servico._obter_perfis_coresso(admin, _ID_KC, 42)

        assert perfis == [_ID_GRUPO]
        admin.get_client_roles_of_user.assert_called_once_with(
            _ID_KC, "client-uuid"
        )

    @override_settings(KEYCLOAK_SUFIXO_CLIENT="qa")
    def test_seleciona_sufixo_configurado(self) -> None:
        """Respeita o ambiente informado na configuração."""
        admin = MagicMock()
        admin.get_clients.return_value = [
            _cliente_sistema(client_id="sgp-prod"),
            _cliente_sistema(client_id="sgp-qa"),
        ]
        admin.get_client_roles_of_user.return_value = []

        perfis = servico._obter_perfis_coresso(admin, _ID_KC, 42)

        assert perfis == []
        admin.get_client_roles_of_user.assert_called_once_with(
            _ID_KC, "client-uuid"
        )

    @override_settings(KEYCLOAK_SUFIXO_CLIENT="qa")
    def test_sem_client_do_ambiente_retorna_erro(self) -> None:
        """Não mistura roles de ambientes diferentes."""
        admin = MagicMock()
        admin.get_clients.return_value = [_cliente_sistema()]

        with pytest.raises(
            servico.ConsultaKeycloakExternaError,
            match="Client do sistema não encontrado",
        ):
            servico._obter_perfis_coresso(admin, _ID_KC, 42)

    @override_settings(KEYCLOAK_SUFIXO_CLIENT="prod")
    def test_clients_ambiguos_retornam_erro(self) -> None:
        """Rejeita múltiplos clients para o mesmo sistema e ambiente."""
        admin = MagicMock()
        admin.get_clients.return_value = [
            _cliente_sistema(client_id="sgp-prod"),
            _cliente_sistema(client_id="outro-prod"),
        ]

        with pytest.raises(
            servico.ConsultaKeycloakExternaError,
            match="Mais de um client",
        ):
            servico._obter_perfis_coresso(admin, _ID_KC, 42)


class TestBuscarDadosFuncionaisExternos:
    """Testa a consulta HTTP ao MS-Abrangência sem rede."""

    def test_retorna_dados_funcionais_validos(self) -> None:
        """Consulta dados pelo login e valida a estrutura do retorno."""
        with patch.object(servico, "get_api_client") as obter:
            obter.return_value.get.return_value = httpx.Response(
                200, json=_FUNCIONAIS
            )

            resultado = servico._buscar_dados_funcionais_externos("1234567")

        assert resultado == _FUNCIONAIS
        obter.assert_called_once_with("abrangencia")
        obter.return_value.get.assert_called_once_with(
            "/api/abrangencia/usuarios/1234567/"
            "dados-funcionais-autenticacao-externa"
        )

    @pytest.mark.parametrize("status_code", [400, 404, 500, 503])
    def test_rejeita_resposta_http_invalida(self, status_code: int) -> None:
        """Diferencia falha HTTP de dados funcionais válidos.

        Args:
            status_code: Status simulado da Abrangência.
        """
        cliente = MagicMock()
        cliente.get.return_value = httpx.Response(status_code)

        with (
            patch.object(servico, "get_api_client", return_value=cliente),
            pytest.raises(
                servico.DadosFuncionaisExternosError,
                match=f"HTTP {status_code}",
            ),
        ):
            servico._buscar_dados_funcionais_externos("1234567")

    def test_rejeita_json_invalido(self) -> None:
        """Converte respostas não JSON em erro de integração."""
        cliente = MagicMock()
        cliente.get.return_value = httpx.Response(200, content=b"nao e json")

        with (
            patch.object(servico, "get_api_client", return_value=cliente),
            pytest.raises(
                servico.DadosFuncionaisExternosError,
                match="JSON inválido",
            ),
        ):
            servico._buscar_dados_funcionais_externos("1234567")

    def test_rejeita_estrutura_invalida(self) -> None:
        """Impede retorno com cargos sem os campos obrigatórios."""
        cliente = MagicMock()
        cliente.get.return_value = httpx.Response(
            200,
            json={**_FUNCIONAIS, "cargos": [{"nome": "Professor"}]},
        )

        with (
            patch.object(servico, "get_api_client", return_value=cliente),
            pytest.raises(
                servico.DadosFuncionaisExternosError,
                match="dados funcionais inválidos",
            ),
        ):
            servico._buscar_dados_funcionais_externos("1234567")


class TestValidarSenhaExterna:
    """Testa a tradução dos resultados de autenticação do Keycloak."""

    def test_autenticacao_valida_retorna_dados(self) -> None:
        """Retorna dados do usuário autenticado."""
        with patch.object(keycloak_admin, "autenticar") as autenticar:
            autenticar.return_value = _AUTENTICADO.copy()
            resultado = servico._validar_senha_externa(
                "1234567", "senha-teste"
            )

        assert resultado == _AUTENTICADO
        autenticar.assert_called_once_with("1234567", "senha-teste")

    @pytest.mark.parametrize("senha", [None, ""])
    def test_senha_ausente_rejeita_credenciais(
        self, senha: str | None
    ) -> None:
        """Rejeita a ausência da senha, mesmo se o SDK autenticar.

        Args:
            senha: Senha nula ou vazia recebida da API.
        """
        with (
            patch.object(
                keycloak_admin,
                "autenticar",
                return_value=_AUTENTICADO.copy(),
            ) as autenticar,
            pytest.raises(servico.CredenciaisExternasInvalidasError),
        ):
            servico._validar_senha_externa("1234567", senha)

        autenticar.assert_called_once_with("1234567", "")

    def test_usuario_inexistente_retorna_erro_especifico(self) -> None:
        """Distingue usuário inexistente de senha incorreta."""
        retorno = {
            "autenticado": False,
            "erro": keycloak_admin.ERRO_USUARIO_NAO_ENCONTRADO,
        }

        with (
            patch.object(keycloak_admin, "autenticar", return_value=retorno),
            pytest.raises(
                servico.UsuarioExternoNaoEncontradoError,
                match="Usuário não encontrado",
            ),
        ):
            servico._validar_senha_externa("1234567", "senha")

    @pytest.mark.parametrize(
        "erro",
        [
            "Invalid user credentials",
            "Invalid username or password",
        ],
    )
    def test_senha_incorreta_retorna_erro_de_credenciais(
        self, erro: str
    ) -> None:
        """Interpreta as mensagens de senha inválida do Keycloak.

        Args:
            erro: Mensagem simulada retornada pelo serviço de login.
        """
        retorno = {"autenticado": False, "erro": erro}

        with (
            patch.object(keycloak_admin, "autenticar", return_value=retorno),
            pytest.raises(servico.CredenciaisExternasInvalidasError),
        ):
            servico._validar_senha_externa("1234567", "senha")

    def test_preserva_timeout_na_causa_da_falha_tecnica(self) -> None:
        """Mantém a exceção original para diagnóstico do fluxo externo."""
        timeout = KeycloakPostError("conteudo-privado", 504)
        with (
            patch.object(keycloak_admin, "obter_admin_keycloak") as admin,
            patch.object(keycloak_admin, "obter_openid_keycloak") as oidc,
            pytest.raises(servico.ConsultaKeycloakExternaError) as falha,
        ):
            admin.return_value.get_users.return_value = [{"username": "teste"}]
            oidc.return_value.token.side_effect = timeout
            servico._validar_senha_externa("teste", "senha")

        assert isinstance(
            falha.value.__cause__, keycloak_admin.EmissaoTokenError
        )
        assert falha.value.__cause__.__cause__ is timeout
        assert "conteudo-privado" not in str(falha.value)

    def test_erro_desconhecido_e_falha_tecnica(self) -> None:
        """Não classifica falhas técnicas como senha incorreta."""
        retorno = {
            "autenticado": False,
            "erro": "temporariamente indisponivel",
        }

        with (
            patch.object(keycloak_admin, "autenticar", return_value=retorno),
            pytest.raises(servico.ConsultaKeycloakExternaError),
        ):
            servico._validar_senha_externa("1234567", "senha")

    def test_excecao_do_keycloak_e_normalizada(self) -> None:
        """Não expõe a exceção interna do Keycloak ao consumidor."""
        with (
            patch.object(
                keycloak_admin,
                "autenticar",
                side_effect=RuntimeError("detalhe interno"),
            ),
            pytest.raises(
                servico.ConsultaKeycloakExternaError,
                match="Falha ao autenticar usuário",
            ),
        ):
            servico._validar_senha_externa("1234567", "senha")


class TestServicoAutenticacaoExterna:
    """Testa a orquestração completa com integrações mockadas."""

    def test_sistema_zero_e_rejeitado_sem_integracoes(self) -> None:
        """Não consulta serviços externos para sistema zero."""
        autenticacao = servico.ServicoAutenticacaoExterna()

        with (
            patch.object(
                servico, "_buscar_dados_funcionais_externos"
            ) as buscar,
            patch.object(servico, "_validar_senha_externa") as validar,
            pytest.raises(servico.CodigoSistemaInvalidoError),
        ):
            autenticacao.autenticar("1234567", "senha", 0)

        buscar.assert_not_called()
        validar.assert_not_called()

    def test_usuario_ausente_nao_consulta_servicos(self) -> None:
        """Não inicia as consultas quando o usuário é ausente."""
        autenticacao = servico.ServicoAutenticacaoExterna()

        with (
            patch.object(
                servico, "_buscar_dados_funcionais_externos"
            ) as buscar,
            pytest.raises(servico.UsuarioExternoNaoEncontradoError),
        ):
            autenticacao.autenticar(None, "senha", 42)

        buscar.assert_not_called()

    def test_retorna_dez_campos_e_id_original_coresso(self) -> None:
        """Compõe o DTO usando o ID CoreSSO, não o UUID Keycloak."""
        admin = MagicMock()
        with (
            patch.object(
                servico,
                "_buscar_dados_funcionais_externos",
                return_value=_FUNCIONAIS.copy(),
            ) as buscar,
            patch.object(
                servico,
                "_validar_senha_externa",
                return_value=_AUTENTICADO.copy(),
            ) as validar,
            patch.object(
                keycloak_admin,
                "obter_admin_keycloak",
                return_value=admin,
            ) as obter_admin,
            patch.object(
                servico,
                "_obter_perfis_coresso",
                return_value=[_ID_GRUPO],
            ) as obter_perfis,
        ):
            resultado = servico.ServicoAutenticacaoExterna().autenticar(
                "1234567", "senha", 42
            )

        assert resultado == {
            "usuarioId": _ID_CORESSO,
            "nome": "Maria Silva",
            "codigoRf": "1234567",
            "numeroDocumento": "00123456789",
            "email": "maria@example.com",
            "perfis": [_ID_GRUPO],
            **_FUNCIONAIS,
        }
        assert len(resultado) == 10
        buscar.assert_called_once_with("1234567")
        validar.assert_called_once_with("1234567", "senha")
        obter_admin.assert_called_once_with()
        obter_perfis.assert_called_once_with(admin, _ID_KC, 42)

    def test_consulta_funcional_antecede_validacao_da_senha(self) -> None:
        """Preserva a ordem de integrações estabelecida pelo legado."""
        eventos = MagicMock()
        eventos.funcionais.return_value = _FUNCIONAIS
        eventos.validar.return_value = {
            **_AUTENTICADO,
            "ativo": False,
        }
        autenticacao = servico.ServicoAutenticacaoExterna()

        with (
            patch.object(
                servico,
                "_buscar_dados_funcionais_externos",
                side_effect=lambda login: eventos.funcionais(login),
            ),
            patch.object(
                servico,
                "_validar_senha_externa",
                side_effect=lambda usuario, senha: eventos.validar(
                    usuario, senha
                ),
            ),
            pytest.raises(servico.UsuarioExternoNaoEncontradoError),
        ):
            autenticacao.autenticar("1234567", "senha", 42)

        assert eventos.mock_calls == [
            call.funcionais("1234567"),
            call.validar("1234567", "senha"),
        ]

    def test_conta_desabilitada_nao_consulta_perfis(self) -> None:
        """Interrompe o fluxo se a conta do Keycloak estiver inativa."""
        autenticacao = servico.ServicoAutenticacaoExterna()

        with (
            patch.object(
                servico,
                "_buscar_dados_funcionais_externos",
                return_value=_FUNCIONAIS,
            ),
            patch.object(
                servico,
                "_validar_senha_externa",
                return_value={**_AUTENTICADO, "ativo": False},
            ),
            patch.object(keycloak_admin, "obter_admin_keycloak") as obter,
            pytest.raises(servico.UsuarioExternoNaoEncontradoError),
        ):
            autenticacao.autenticar("1234567", "senha", 42)

        obter.assert_not_called()

    def test_falha_na_consulta_de_perfis_e_normalizada(self) -> None:
        """Converte falha inesperada no SDK para erro de integração."""
        autenticacao = servico.ServicoAutenticacaoExterna()

        with (
            patch.object(
                servico,
                "_buscar_dados_funcionais_externos",
                return_value=_FUNCIONAIS,
            ),
            patch.object(
                servico,
                "_validar_senha_externa",
                return_value=_AUTENTICADO,
            ),
            patch.object(
                keycloak_admin,
                "obter_admin_keycloak",
                side_effect=RuntimeError("conexao indisponivel"),
            ),
            pytest.raises(
                servico.ConsultaKeycloakExternaError,
                match="Falha ao consultar os perfis",
            ),
        ):
            autenticacao.autenticar("1234567", "senha", 42)

    def test_falha_de_negocio_em_perfis_e_preservada(self) -> None:
        """Não troca o motivo da falha de metadados CoreSSO."""
        autenticacao = servico.ServicoAutenticacaoExterna()
        admin = MagicMock()
        erro = servico.ConsultaKeycloakExternaError("metadados invalidos")

        with (
            patch.object(
                servico,
                "_buscar_dados_funcionais_externos",
                return_value=_FUNCIONAIS,
            ),
            patch.object(
                servico,
                "_validar_senha_externa",
                return_value=_AUTENTICADO,
            ),
            patch.object(
                keycloak_admin,
                "obter_admin_keycloak",
                return_value=admin,
            ),
            patch.object(
                servico,
                "_obter_perfis_coresso",
                side_effect=erro,
            ),
            pytest.raises(
                servico.ConsultaKeycloakExternaError,
                match="metadados invalidos",
            ),
        ):
            autenticacao.autenticar("1234567", "senha", 42)

    def test_usuario_sem_id_coresso_mantem_none(self) -> None:
        """Não substitui UUID CoreSSO ausente pelo UUID Keycloak."""
        with (
            patch.object(
                servico,
                "_buscar_dados_funcionais_externos",
                return_value=_FUNCIONAIS,
            ),
            patch.object(
                servico,
                "_validar_senha_externa",
                return_value={**_AUTENTICADO, "id_coresso": None},
            ),
            patch.object(
                keycloak_admin,
                "obter_admin_keycloak",
                return_value=MagicMock(),
            ),
            patch.object(
                servico,
                "_obter_perfis_coresso",
                return_value=[],
            ),
        ):
            resultado = servico.ServicoAutenticacaoExterna().autenticar(
                "1234567", "senha", 42
            )

        assert resultado["usuarioId"] is None
