"""Cobre ramos de erro e operações administrativas do adaptador Keycloak."""

import json
from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from keycloak.exceptions import (
    KeycloakAuthenticationError,
    KeycloakGetError,
    KeycloakPostError,
    KeycloakPutError,
)
from requests.exceptions import Timeout  # type: ignore[import-untyped]

from apps.provedores.contratos import (
    UsuarioIdentidade,
    UsuarioIdentidadeCompatibilidade,
)
from apps.provedores.excecoes import (
    ContaJaExisteError,
    ContaNaoEncontradaError,
    PoliticaSenhaIncompativelError,
    ProvedorIndisponivelError,
    TempoLimiteProvedorError,
)
from apps.provedores.keycloak import ProvedorKeycloak

_CONTA = UsuarioIdentidade(
    id="conta-1",
    login="1234567",
    nome="Maria Silva",
    email=None,
    ativo=True,
)


@pytest.fixture
def admin() -> Iterator[MagicMock]:
    """Isola a fronteira de rede do cliente administrativo."""
    with patch("keycloak.KeycloakAdmin") as obter:
        yield obter.return_value


def _cadastro(**alteracoes: object) -> dict:
    cadastro: dict = {
        "id": "conta-1",
        "username": "1234567",
        "firstName": "Maria",
        "lastName": "Silva",
        "enabled": True,
        "attributes": {"rf": ["1234567"], "cpf": ["00123456789"]},
    }
    cadastro.update(alteracoes)
    return cadastro


class TestBuscaPorLogin:
    """Busca de conta pelo login exato."""

    def test_resposta_que_nao_e_lista(self, admin: MagicMock) -> None:
        """Resposta que não é lista indica indisponibilidade do provedor."""
        admin.get_users.return_value = {"id": "x"}

        with pytest.raises(ProvedorIndisponivelError):
            ProvedorKeycloak().buscar_usuario_por_login("1234567")

    @pytest.mark.parametrize(
        "usuario", ["texto", {"id": "x"}, {"username": 1}]
    )
    def test_item_malformado(self, admin: MagicMock, usuario: object) -> None:
        """Item da lista sem username textual indica indisponibilidade."""
        admin.get_users.return_value = [usuario]

        with pytest.raises(ProvedorIndisponivelError):
            ProvedorKeycloak().buscar_usuario_por_login("1234567")

    def test_ignora_capitalizacao_e_descarta_outro_username(
        self, admin: MagicMock
    ) -> None:
        """Compara o username sem diferenciar maiúsculas e descarta outros."""
        admin.get_users.return_value = [
            _cadastro(id="outra", username="7654321"),
            _cadastro(username="ABC"),
        ]

        conta = ProvedorKeycloak().buscar_usuario_por_login("abc")

        assert conta is not None
        assert conta.id == "conta-1"

    def test_sem_correspondencia_retorna_none(self, admin: MagicMock) -> None:
        """Retorna None quando nenhum username corresponde ao login."""
        admin.get_users.return_value = [_cadastro(username="7654321")]

        assert ProvedorKeycloak().buscar_usuario_por_login("1234567") is None


def test_cadastro_que_nao_e_dict_e_indisponibilidade(
    admin: MagicMock,
) -> None:
    """Rejeita cadastro bruto em formato inesperado."""
    admin.get_user.return_value = ["inesperado"]

    with pytest.raises(ProvedorIndisponivelError):
        ProvedorKeycloak().obter_usuario("conta-1")


class TestPrepararAlteracaoSenha:
    """Preparação da conta para trocar a senha."""

    def test_remove_somente_a_troca_obrigatoria(
        self, admin: MagicMock
    ) -> None:
        """Remove UPDATE_PASSWORD e preserva as demais ações obrigatórias."""
        admin.get_realm.return_value = {
            "passwordPolicy": "length(8) and passwordHistory(5)"
        }
        admin.get_user.return_value = _cadastro(
            requiredActions=["UPDATE_PASSWORD", "VERIFY_EMAIL"]
        )

        ProvedorKeycloak().preparar_alteracao_senha(
            "conta-1", historico_minimo=5
        )

        admin.update_user.assert_called_once_with(
            user_id="conta-1", payload={"requiredActions": ["VERIFY_EMAIL"]}
        )

    def test_sem_troca_obrigatoria_nao_atualiza(
        self, admin: MagicMock
    ) -> None:
        """Não atualiza a conta quando não há troca obrigatória de senha."""
        admin.get_realm.return_value = {"passwordPolicy": "passwordHistory(9)"}
        admin.get_user.return_value = _cadastro(requiredActions=[])

        ProvedorKeycloak().preparar_alteracao_senha(
            "conta-1", historico_minimo=5
        )

        admin.update_user.assert_not_called()

    @pytest.mark.parametrize(
        "politica", ["", "length(8)", "passwordHistory(2)"]
    )
    def test_historico_insuficiente(
        self, admin: MagicMock, politica: str
    ) -> None:
        """Política sem histórico mínimo de senhas é incompatível."""
        admin.get_realm.return_value = {"passwordPolicy": politica}

        with pytest.raises(PoliticaSenhaIncompativelError):
            ProvedorKeycloak().preparar_alteracao_senha(
                "conta-1", historico_minimo=5
            )


class TestAtivarUsuario:
    """Ativação de conta no Keycloak."""

    def test_ativa_a_conta(self, admin: MagicMock) -> None:
        """Habilita a conta pelo identificador informado."""
        ProvedorKeycloak().ativar_usuario("conta-1")

        admin.enable_user.assert_called_once_with(user_id="conta-1")

    def test_conta_inexistente(self, admin: MagicMock) -> None:
        """Resposta 404 do provedor vira ContaNaoEncontradaError."""
        admin.enable_user.side_effect = KeycloakPutError(response_code=404)

        with pytest.raises(ContaNaoEncontradaError):
            ProvedorKeycloak().ativar_usuario("conta-1")

    @pytest.mark.parametrize(
        ("erro", "esperado"),
        [
            (KeycloakPutError(response_code=500), ProvedorIndisponivelError),
            (KeycloakPutError(response_code=504), TempoLimiteProvedorError),
            (OSError("rede"), ProvedorIndisponivelError),
        ],
    )
    def test_falhas_tecnicas(
        self, admin: MagicMock, erro: Exception, esperado: type[Exception]
    ) -> None:
        """Falhas técnicas e timeouts são traduzidos para erros neutros."""
        admin.enable_user.side_effect = erro

        with pytest.raises(esperado):
            ProvedorKeycloak().ativar_usuario("conta-1")


class TestReiniciarSenha:
    """Reinício de senha no Keycloak."""

    def test_define_senha_do_usuario(self, admin: MagicMock) -> None:
        """Define a senha informada, sem troca obrigatória."""
        ProvedorKeycloak().reiniciar_senha(_CONTA, "Sgp4567", False)

        admin.set_user_password.assert_called_once_with(
            user_id="conta-1", password="Sgp4567", temporary=False
        )

    def test_conta_inexistente(self, admin: MagicMock) -> None:
        """Resposta 404 do provedor vira ContaNaoEncontradaError."""
        admin.set_user_password.side_effect = KeycloakPutError(
            response_code=404
        )

        with pytest.raises(ContaNaoEncontradaError):
            ProvedorKeycloak().reiniciar_senha(_CONTA, "Sgp4567")

    @pytest.mark.parametrize(
        ("erro", "esperado"),
        [
            (KeycloakPutError(response_code=500), ProvedorIndisponivelError),
            (KeycloakPutError(response_code=504), TempoLimiteProvedorError),
            (OSError("rede"), ProvedorIndisponivelError),
            (Timeout("lento"), TempoLimiteProvedorError),
        ],
    )
    def test_falhas_tecnicas(
        self, admin: MagicMock, erro: Exception, esperado: type[Exception]
    ) -> None:
        """Falhas técnicas e timeouts são traduzidos para erros neutros."""
        admin.set_user_password.side_effect = erro

        with pytest.raises(esperado):
            ProvedorKeycloak().reiniciar_senha(_CONTA, "Sgp4567")


class TestLimparHistoricoSenhas:
    """Limpeza do histórico de senhas."""

    def test_remove_senha_e_historico_e_preserva_outras_credenciais(
        self, admin: MagicMock
    ) -> None:
        """Remove senha e histórico e preserva outras credenciais, como OTP."""
        admin.get_credentials.return_value = [
            {"id": "c1", "type": "password"},
            {"id": "c2", "type": "password-history"},
            {"id": "c3", "type": "otp"},
        ]

        removidas = ProvedorKeycloak().limpar_historico_senhas_por_usuario(
            "conta-1"
        )

        assert removidas == 2
        assert [
            chamada.kwargs["credential_id"]
            for chamada in admin.delete_credential.call_args_list
        ] == ["c1", "c2"]

    def test_sem_credenciais_retorna_zero(self, admin: MagicMock) -> None:
        """Sem credenciais, nada é removido e retorna zero."""
        admin.get_credentials.return_value = []

        assert (
            ProvedorKeycloak().limpar_historico_senhas_por_usuario("conta-1")
            == 0
        )
        admin.delete_credential.assert_not_called()

    def test_conta_inexistente(self, admin: MagicMock) -> None:
        """Resposta 404 do provedor vira ContaNaoEncontradaError."""
        admin.get_credentials.side_effect = KeycloakPutError(response_code=404)

        with pytest.raises(ContaNaoEncontradaError):
            ProvedorKeycloak().limpar_historico_senhas_por_usuario("conta-1")

    def test_falha_tecnica(self, admin: MagicMock) -> None:
        """Falha técnica vira ProvedorIndisponivelError."""
        admin.get_credentials.side_effect = OSError("rede")

        with pytest.raises(ProvedorIndisponivelError):
            ProvedorKeycloak().limpar_historico_senhas_por_usuario("conta-1")


class TestNormalizacaoDeCompatibilidade:
    """Normalização do cadastro bruto."""

    @pytest.mark.parametrize(
        "cadastro",
        [
            _cadastro(id=""),
            _cadastro(id=None),
            _cadastro(requiredActions="UPDATE_PASSWORD"),
            _cadastro(attributes=["rf"]),
            _cadastro(enabled="sim"),
            _cadastro(firstName=1),
            _cadastro(lastName=[]),
        ],
    )
    def test_cadastro_invalido_e_indisponibilidade(
        self, cadastro: dict
    ) -> None:
        """Cadastros malformados indicam indisponibilidade do provedor."""
        with pytest.raises(ProvedorIndisponivelError):
            ProvedorKeycloak()._normalizar_compatibilidade(cadastro)

    def test_cadastro_valido_expoe_acoes_e_troca_obrigatoria(self) -> None:
        """Cadastro válido expõe as ações e a troca obrigatória de senha."""
        conta = ProvedorKeycloak()._normalizar_compatibilidade(
            _cadastro(requiredActions=["UPDATE_PASSWORD"])
        )

        assert conta.precisa_atualizar_senha is True
        assert conta.acoes_obrigatorias == ("UPDATE_PASSWORD",)


class TestValidarCredenciais:
    """Validação de credenciais pelo Direct Grant."""

    @pytest.fixture
    def openid(self) -> Iterator[MagicMock]:
        with patch.object(ProvedorKeycloak, "_obter_openid_keycloak") as obter:
            yield obter.return_value

    def _conta(
        self, **alteracoes: object
    ) -> tuple[ProvedorKeycloak, UsuarioIdentidadeCompatibilidade]:
        provedor = ProvedorKeycloak()
        return provedor, provedor._normalizar_compatibilidade(
            _cadastro(**alteracoes)
        )

    @pytest.mark.parametrize(
        "token", [None, [], {}, {"access_token": ""}, {"access_token": 1}]
    )
    def test_token_invalido_e_indisponibilidade(
        self, openid: MagicMock, token: object
    ) -> None:
        """Token sem access_token válido indica indisponibilidade."""
        provedor, conta = self._conta()
        openid.token.return_value = token

        with pytest.raises(ProvedorIndisponivelError):
            provedor.validar_credenciais(conta, "senha")

    def test_token_valido(self, openid: MagicMock) -> None:
        """Token com access_token retorna 'credencial_valida'."""
        provedor, conta = self._conta()
        openid.token.return_value = {"access_token": "abc"}

        assert provedor.validar_credenciais(conta, "senha") == (
            "credencial_valida"
        )

    @pytest.mark.parametrize(
        "erro", [OSError("rede"), TypeError("sdk"), Timeout("lento")]
    )
    def test_falha_tecnica(self, openid: MagicMock, erro: Exception) -> None:
        """Falhas técnicas na validação viram ProvedorIndisponivelError."""
        provedor, conta = self._conta()
        openid.token.side_effect = erro

        with pytest.raises(ProvedorIndisponivelError):
            provedor.validar_credenciais(conta, "senha")

    def test_status_inesperado_na_recusa(self, openid: MagicMock) -> None:
        """Status inesperado na recusa indica indisponibilidade."""
        provedor, conta = self._conta()
        openid.token.side_effect = KeycloakPostError(response_code=500)

        with pytest.raises(ProvedorIndisponivelError):
            provedor.validar_credenciais(conta, "senha")

    def test_corpo_de_recusa_nao_json(self, openid: MagicMock) -> None:
        """Corpo de recusa que não é JSON indica indisponibilidade."""
        provedor, conta = self._conta()
        openid.token.side_effect = KeycloakPostError(
            response_code=401, response_body=b"<html>"
        )

        with pytest.raises(ProvedorIndisponivelError):
            provedor.validar_credenciais(conta, "senha")

    @pytest.mark.parametrize(
        "corpo", [b"[]", json.dumps({"error": "outro"}).encode()]
    )
    def test_recusa_que_nao_e_invalid_grant(
        self, openid: MagicMock, corpo: bytes
    ) -> None:
        """Recusa sem invalid_grant indica indisponibilidade."""
        provedor, conta = self._conta()
        openid.token.side_effect = KeycloakAuthenticationError(
            response_code=401, response_body=corpo
        )

        with pytest.raises(ProvedorIndisponivelError):
            provedor.validar_credenciais(conta, "senha")

    @pytest.mark.parametrize(
        ("cadastro", "esperado"),
        [
            (
                {"requiredActions": ["UPDATE_PASSWORD"]},
                "troca_obrigatoria",
            ),
            (
                {"requiredActions": ["UPDATE_PASSWORD", "VERIFY_EMAIL"]},
                "credencial_rejeitada",
            ),
            ({"requiredActions": []}, "credencial_rejeitada"),
            (
                {"requiredActions": ["UPDATE_PASSWORD"], "enabled": False},
                "credencial_rejeitada",
            ),
        ],
    )
    def test_invalid_grant_por_conta_incompleta(
        self,
        openid: MagicMock,
        cadastro: dict,
        esperado: str,
    ) -> None:
        """invalid_grant só é troca obrigatória com UPDATE_PASSWORD."""
        provedor, conta = self._conta(**cadastro)
        openid.token.side_effect = KeycloakPostError(
            response_code=400,
            response_body=json.dumps(
                {
                    "error": "invalid_grant",
                    "error_description": "Account is not fully set up",
                }
            ).encode(),
        )

        assert provedor.validar_credenciais(conta, "senha") == esperado

    def test_invalid_grant_com_senha_incorreta(
        self, openid: MagicMock
    ) -> None:
        """invalid_grant com senha incorreta rejeita a credencial."""
        provedor, conta = self._conta()
        openid.token.side_effect = KeycloakPostError(
            response_code=401,
            response_body=json.dumps(
                {
                    "error": "invalid_grant",
                    "error_description": "Invalid user credentials",
                }
            ).encode(),
        )

        assert provedor.validar_credenciais(conta, "errada") == (
            "credencial_rejeitada"
        )


class TestCriarUsuario:
    """Criação de conta no Keycloak."""

    def _criar(self, **alteracoes: object) -> UsuarioIdentidadeCompatibilidade:
        dados: dict = {
            "login": "1234567",
            "senha": "Sgp4567",
            "nome": "Maria da Silva",
            "email": "maria@example.com",
            "rf": "1234567",
            "cpf": "00123456789",
        }
        dados.update(alteracoes)
        return ProvedorKeycloak().criar_usuario(**dados)

    def test_monta_payload_e_normaliza_o_cadastro_criado(
        self, admin: MagicMock
    ) -> None:
        """Monta o payload do cadastro e normaliza a conta criada."""
        admin.create_user.return_value = "conta-1"
        admin.get_user.return_value = _cadastro()

        conta = self._criar(com_senha_temporaria=True)

        payload = admin.create_user.call_args.args[0]
        assert payload["username"] == "1234567"
        assert payload["firstName"] == "Maria"
        assert payload["lastName"] == "da Silva"
        assert payload["email"] == "maria@example.com"
        assert payload["credentials"] == [
            {"type": "password", "value": "Sgp4567", "temporary": True}
        ]
        assert payload["attributes"]["cpf"] == ["00123456789"]
        assert payload["attributes"]["rf"] == ["1234567"]
        assert payload["attributes"]["fonte"] == ["eol"]
        assert payload["attributes"]["id_coresso"][0]
        assert conta.id == "conta-1"

    def test_sem_email_omite_o_campo(self, admin: MagicMock) -> None:
        """Sem e-mail, o campo não é enviado ao provedor."""
        admin.create_user.return_value = "conta-1"
        admin.get_user.return_value = _cadastro()

        self._criar(email=None)

        assert "email" not in admin.create_user.call_args.args[0]

    def test_cria_conta_externa_sem_credenciais(
        self, admin: MagicMock
    ) -> None:
        """Envia CPF e ID de compatibilidade ao provisionar sem RF e senha."""
        cpf = "00123456789"
        admin.create_user.return_value = "conta-1"

        def cadastro_criado(usuario_id: str) -> dict:
            return {"id": usuario_id, **admin.create_user.call_args.args[0]}

        admin.get_user.side_effect = cadastro_criado

        conta = self._criar(login=cpf, senha=None, email=None, rf=None)

        payload = admin.create_user.call_args.args[0]
        assert "credentials" not in payload
        assert "rf" not in payload["attributes"]
        assert conta.cpf == cpf
        assert conta.rf is None
        assert conta.id_coresso == payload["attributes"]["id_coresso"][0]

    @pytest.mark.parametrize("nome", ["", "   "])
    def test_nome_vazio_nao_chama_o_provedor(
        self, admin: MagicMock, nome: str
    ) -> None:
        """Nome vazio é rejeitado antes de chamar o provedor."""
        with pytest.raises(ProvedorIndisponivelError):
            self._criar(nome=nome)

        admin.create_user.assert_not_called()

    def test_conflito_de_cadastro(self, admin: MagicMock) -> None:
        """Resposta 409 vira ContaJaExisteError."""
        admin.create_user.side_effect = KeycloakPostError(response_code=409)

        with pytest.raises(ContaJaExisteError):
            self._criar()

    @pytest.mark.parametrize(
        ("erro", "esperado"),
        [
            (KeycloakPostError(response_code=500), ProvedorIndisponivelError),
            (KeycloakPostError(response_code=504), TempoLimiteProvedorError),
            (OSError("rede"), ProvedorIndisponivelError),
            (KeyError("Location"), ProvedorIndisponivelError),
            (TypeError("sdk"), ProvedorIndisponivelError),
            (ValueError("sdk"), ProvedorIndisponivelError),
        ],
    )
    def test_falhas_na_criacao(
        self, admin: MagicMock, erro: Exception, esperado: type[Exception]
    ) -> None:
        """Falhas do SDK ou do transporte são traduzidas na criação."""
        admin.create_user.side_effect = erro

        with pytest.raises(esperado):
            self._criar()

    @pytest.mark.parametrize("identificador", [None, "", "  ", 10])
    def test_identificador_invalido_devolvido_pelo_sdk(
        self, admin: MagicMock, identificador: object
    ) -> None:
        """Identificador inválido do SDK indica indisponibilidade."""
        admin.create_user.return_value = identificador

        with pytest.raises(ProvedorIndisponivelError):
            self._criar()

    @pytest.mark.parametrize(
        "erro",
        [KeycloakGetError(response_code=404), TypeError("sdk")],
    )
    def test_cadastro_nao_confirmado_apos_criacao(
        self, admin: MagicMock, erro: Exception
    ) -> None:
        """Falha ao reler o cadastro criado indica resultado incerto."""
        admin.create_user.return_value = "conta-1"
        admin.get_user.side_effect = erro

        with pytest.raises(ProvedorIndisponivelError):
            self._criar()
