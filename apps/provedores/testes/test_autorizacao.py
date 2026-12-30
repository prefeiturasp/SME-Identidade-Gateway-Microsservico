"""Consulta de concessões estáticas sem avaliação das roles de um usuário."""

import json
from copy import deepcopy
from typing import Any
from unittest.mock import Mock, patch
from uuid import UUID

from django.test import SimpleTestCase, override_settings
from keycloak.exceptions import KeycloakError

from apps.provedores.autorizacao import ProvedorAutorizacaoKeycloak, _atributo
from apps.provedores.contratos import AcessoAutorizacao
from apps.provedores.excecoes import ProvedorIndisponivelError
from apps.provedores.fabrica import obter_provedor_autorizacao

PERFIL = UUID("aaaaaaaa-0000-0000-0000-000000000001")
FABRICA = "apps.provedores.autorizacao.obter_admin_keycloak"


class TestAutorizacaoKeycloak(SimpleTestCase):
    """Exige concessões explícitas e rejeita políticas contextuais."""

    def setUp(self) -> None:
        """Prepara uma concessão positiva sobre um módulo raiz do SGP."""
        self.admin = Mock()
        self.client_kc: dict[str, Any] = {
            "id": "client",
            "enabled": True,
            "authorizationServicesEnabled": True,
            "attributes": {
                "coresso_sis_id": "1000",
                "identidade.authz.status": "pronto",
            },
        }
        self.admin.get_clients.return_value = [self.client_kc]
        self.admin.get_client.return_value = self.client_kc
        self.admin.get_client_roles.return_value = [
            {
                "id": "role",
                "attributes": {"coresso_gru_id": [str(PERFIL)]},
            }
        ]
        self.permission: dict[str, Any] = {
            "id": "permission",
            "name": f"identidade:acesso:{PERFIL}:10",
            "type": "scope",
            "logic": "POSITIVE",
        }
        self.admin.get_client_authz_permissions.return_value = [
            self.permission
        ]
        associadas = self.admin.get_client_authz_permission_associated_policies
        associadas.return_value = [{"id": "policy"}]
        self.policy: dict[str, Any] = {
            "id": "policy",
            "type": "role",
            "logic": "POSITIVE",
            "config": {
                "roles": json.dumps([{"id": "role", "required": True}])
            },
        }
        self.admin.get_client_authz_policy.return_value = self.policy
        self.admin.get_client_authz_policy_resources.return_value = [
            {"_id": "resource"}
        ]
        self.admin.get_client_authz_policy_scopes.return_value = [
            {"name": "alterar"},
            {"name": "consultar"},
            {"name": "consultar"},
        ]
        self.resource: dict[str, Any] = {
            "attributes": {
                "coresso_sis_id": ["1000"],
                "coresso_mod_id": ["10"],
                "modulo_raiz": ["true"],
            }
        }
        self.admin.get_client_authz_resource.return_value = self.resource

    def consultar(self) -> list[AcessoAutorizacao]:
        """Executa o adaptador com a API administrativa substituída."""
        with patch(FABRICA, return_value=self.admin):
            return ProvedorAutorizacaoKeycloak().consultar(PERFIL)

    def test_retorna_recurso_com_nomes_de_acoes_unicos(self) -> None:
        """Preserva os scopes sem convertê-los em códigos legados."""
        self.admin.get_client_authz_permissions.return_value += [
            {**self.permission, "name": "identidade:acesso:outro:10"},
        ]
        assert self.consultar() == [
            {
                "recurso": {
                    "id": "resource",
                    "atributos": self.resource["attributes"],
                },
                "acoes": ["alterar", "consultar"],
            }
        ]
        self.admin.get_users.assert_not_called()

    def test_perfil_ausente_inativo_e_atributos_sem_interpretacao(
        self,
    ) -> None:
        """Mantém a validação do perfil e envia metadados sem filtro legado."""
        self.resource["attributes"]["modulo_raiz"] = ["false"]
        assert self.consultar()[0]["recurso"]["atributos"]["modulo_raiz"] == [
            "false"
        ]
        self.admin.get_client_roles.return_value[0]["attributes"][
            "identidade.ativo"
        ] = ["false"]
        assert self.consultar() == []
        self.admin.get_client_roles.return_value = []
        assert self.consultar() == []

    def test_client_ausente_ambiguo_ou_nao_disponivel(self) -> None:
        """Não interpreta configuração incompleta como ausência de acessos."""
        for clients in [[], [self.client_kc, self.client_kc]]:
            with self.subTest(clients=clients):
                self.admin.get_clients.return_value = clients
                with self.assertRaises(ProvedorIndisponivelError):
                    self.consultar()
        self.admin.get_clients.return_value = [self.client_kc]
        for campo in ["enabled", "authorizationServicesEnabled"]:
            with self.subTest(campo=campo):
                self.client_kc[campo] = False
                with self.assertRaises(ProvedorIndisponivelError):
                    self.consultar()
                self.client_kc[campo] = True
        self.client_kc["attributes"]["identidade.authz.status"] = "carregando"
        with self.assertRaises(ProvedorIndisponivelError):
            self.consultar()

    def test_roles_ambiguas(self) -> None:
        """Rejeita mais de uma role com o mesmo identificador original."""
        self.admin.get_client_roles.return_value *= 2
        with self.assertRaises(ProvedorIndisponivelError):
            self.consultar()

    def test_politicas_nao_equivalentes_nao_concedem_acesso(self) -> None:
        """Falha para negação, contexto adicional ou role diferente."""
        casos = [
            ("permission", "type", "resource"),
            ("permission", "logic", "NEGATIVE"),
            ("policy", "type", "aggregate"),
            ("policy", "logic", "NEGATIVE"),
            ("policy", "config", {"roles": '[{"id":"outra"}]'}),
            ("policy", "config", {"roles": "invalido"}),
        ]
        for objeto, campo, valor in casos:
            alvo = self.permission if objeto == "permission" else self.policy
            original = deepcopy(alvo)
            with self.subTest(objeto=objeto, campo=campo):
                alvo[campo] = valor
                with self.assertRaises(ProvedorIndisponivelError):
                    self.consultar()
            alvo.clear()
            alvo.update(original)
        associadas = self.admin.get_client_authz_permission_associated_policies
        associadas.return_value *= 2
        with self.assertRaises(ProvedorIndisponivelError):
            self.consultar()

    def test_recursos_ou_scopes_incompativeis(self) -> None:
        """Rejeita configuração inválida no provedor."""
        self.admin.get_client_authz_policy_resources.return_value = []
        with self.assertRaises(ProvedorIndisponivelError):
            self.consultar()
        self.admin.get_client_authz_policy_resources.return_value = [
            {"_id": "resource"}
        ]
        self.resource["attributes"]["coresso_sis_id"] = ["176"]
        assert self.consultar()[0]["recurso"]["atributos"][
            "coresso_sis_id"
        ] == ["176"]
        self.resource["attributes"]["coresso_sis_id"] = ["1000"]
        self.admin.get_client_authz_policy_scopes.return_value = []
        with self.assertRaises(ProvedorIndisponivelError):
            self.consultar()
        self.admin.get_client_authz_policy_scopes.return_value = [
            {"name": "executar"}
        ]
        assert self.consultar()[0]["acoes"] == ["executar"]
        self.admin.get_client_authz_policy_scopes.return_value = [{"name": ""}]
        with self.assertRaises(ProvedorIndisponivelError):
            self.consultar()

    def test_carga_alterada_durante_leitura(self) -> None:
        """Rejeita uma consulta atravessada por uma nova sincronização."""
        final = deepcopy(self.client_kc)
        final["attributes"]["identidade.authz.versao"] = "nova"
        self.admin.get_client.side_effect = [self.client_kc, final]
        with self.assertRaises(ProvedorIndisponivelError):
            self.consultar()

    def test_atributos_e_acoes_sem_equivalencia_sao_preservados(self) -> None:
        """Normaliza a estrutura sem atribuir significado aos metadados."""
        self.resource["attributes"] = {
            "externo": "identificador-opaco",
            "multiplos": ["a", "b"],
        }
        assert self.consultar()[0]["recurso"]["atributos"] == {
            "externo": ["identificador-opaco"],
            "multiplos": ["a", "b"],
        }
        self.resource["attributes"] = None
        assert self.consultar()[0]["recurso"]["atributos"] == {}
        self.admin.get_client_authz_policy_scopes.return_value = [
            {"name": None}
        ]
        with self.assertRaises(ProvedorIndisponivelError):
            self.consultar()

    def test_erro_administrativo_e_neutro(self) -> None:
        """Encapsula falha do SDK no contrato do adaptador."""
        with (
            patch(FABRICA, side_effect=KeycloakError("interno")),
            self.assertRaises(ProvedorIndisponivelError),
        ):
            ProvedorAutorizacaoKeycloak().consultar(PERFIL)

    def test_atributos_e_fabrica(self) -> None:
        """Suporta atributos opcionais e uma implementação configurável."""
        assert _atributo({"attributes": None}, "campo") == ""
        assert _atributo({"attributes": {"campo": []}}, "campo") == ""
        assert isinstance(
            obter_provedor_autorizacao(), ProvedorAutorizacaoKeycloak
        )
        with (
            override_settings(PROVEDOR_AUTORIZACAO="nao.existe"),
            self.assertRaises(ProvedorIndisponivelError),
        ):
            obter_provedor_autorizacao()


@override_settings(KEYCLOAK_SUFIXO_CLIENT="qa")
class TestAtribuicaoPerfilKeycloak(SimpleTestCase):
    """Valida a atribuição de client roles no Keycloak."""

    def setUp(self) -> None:
        """Configura o client e a role utilizados nos testes."""
        self.admin = Mock()

        self.client_kc = {
            "id": "client-1",
            "clientId": "sgp-qa",
            "attributes": {
                "coresso_sis_id": ["1000"],
            },
        }

        self.role: dict[str, Any] = {
            "id": "role-cj",
            "name": "Professor_CJ",
            "attributes": {
                "coresso_gru_id": [str(PERFIL).upper()],
                "coresso_sis_id": ["1000"],
            },
        }

        self.admin.get_clients.return_value = [self.client_kc]
        self.admin.get_client_roles.return_value = [self.role]
        self.admin.get_client_roles_of_user.return_value = []

    def atribuir(self) -> None:
        """Executa a atribuição com o cliente administrativo simulado."""
        with patch(FABRICA, return_value=self.admin):
            ProvedorAutorizacaoKeycloak().atribuir_perfil(
                usuario_id="conta-1",
                perfil=PERFIL,
            )

    def remover(self) -> None:
        """Executa a remoção com o cliente administrativo simulado."""
        with patch(FABRICA, return_value=self.admin):
            ProvedorAutorizacaoKeycloak().remover_perfil(
                usuario_id="conta-1",
                perfil=PERFIL,
            )

    def test_atribui_perfil(self) -> None:
        """Atribui exclusivamente a role correspondente ao perfil."""
        self.admin.get_clients.return_value += [
            {
                **self.client_kc,
                "id": "client-prod",
                "clientId": "sgp-prod",
            }
        ]

        self.admin.get_client_roles.return_value += [
            {
                "id": "outra-role",
                "name": "Outro_Perfil",
            }
        ]

        self.admin.get_client_roles_of_user.return_value = [
            {"id": "outra-role"}
        ]

        self.atribuir()

        self.admin.assign_client_role.assert_called_once_with(
            "conta-1",
            "client-1",
            [
                {
                    "id": "role-cj",
                    "name": "Professor_CJ",
                }
            ],
        )

    def test_perfil_ja_atribuido(self) -> None:
        """Não repite a atribuição quando a role já estiver vinculada."""
        self.admin.get_client_roles_of_user.return_value = [
            {"id": "role-cj"}
        ]

        self.atribuir()

        self.admin.assign_client_role.assert_not_called()

    def test_client_nao_encontrado_ou_ambiguo(self) -> None:
        """Impede a atribuição sem um client correspondente único."""
        for clients in (
            [],
            [self.client_kc, self.client_kc],
            [
                {
                    **self.client_kc,
                    "clientId": "sgp-prod",
                }
            ],
            [
                {
                    **self.client_kc,
                    "attributes": {"coresso_sis_id": ["999"]},
                }
            ],
        ):
            with self.subTest(clients=clients):
                self.admin.get_clients.return_value = clients

                with self.assertRaises(ProvedorIndisponivelError):
                    self.atribuir()

                self.admin.assign_client_role.assert_not_called()

    def test_role_nao_encontrada_ou_ambigua(self) -> None:
        """Impede a atribuição sem uma role correspondente única."""
        for roles in (
            [],
            [self.role, self.role],
        ):
            with self.subTest(roles=roles):
                self.admin.get_client_roles.return_value = roles

                with self.assertRaises(ProvedorIndisponivelError):
                    self.atribuir()

                self.admin.assign_client_role.assert_not_called()

    def test_role_com_sistema_divergente(self) -> None:
        """Não atribui uma role vinculada a outro sistema."""
        self.role["attributes"]["coresso_sis_id"] = ["999"]

        with self.assertRaises(ProvedorIndisponivelError):
            self.atribuir()

        self.admin.assign_client_role.assert_not_called()

    def test_falha_na_atribuicao(self) -> None:
        """Traduz uma falha técnica durante a atribuição."""
        self.admin.assign_client_role.side_effect = KeycloakError(
            response_code=503,
        )

        with self.assertRaises(ProvedorIndisponivelError):
            self.atribuir()

    def test_remove_perfil(self) -> None:
        """Remove exclusivamente a role correspondente ao perfil."""
        self.admin.get_client_roles_of_user.return_value = [
            {"id": "role-cj"},
            {"id": "outra-role"},
        ]

        self.remover()

        self.admin.delete_client_roles_of_user.assert_called_once_with(
            "conta-1",
            "client-1",
            [
                {
                    "id": "role-cj",
                    "name": "Professor_CJ",
                }
            ],
        )

        self.admin.assign_client_role.assert_not_called()

    def test_perfil_nao_atribuido(self) -> None:
        """Não realiza alterações quando a role não estiver vinculada."""
        self.admin.get_client_roles_of_user.return_value = [
            {"id": "outra-role"},
        ]

        self.remover()

        self.admin.delete_client_roles_of_user.assert_not_called()
        self.admin.assign_client_role.assert_not_called()

    def test_falha_na_remocao(self) -> None:
        """Traduz uma falha técnica durante a remoção."""
        self.admin.get_client_roles_of_user.return_value = [
            {"id": "role-cj"},
        ]

        self.admin.delete_client_roles_of_user.side_effect = KeycloakError(
            response_code=503,
        )

        with self.assertRaises(ProvedorIndisponivelError):
            self.remover()
