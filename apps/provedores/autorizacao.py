"""Consulta administrativa das concessões estáticas por perfil no Keycloak."""

import json
from typing import Any
from uuid import UUID

from django.conf import settings
from keycloak.exceptions import KeycloakError

from apps.autenticacao.keycloak_admin import obter_admin_keycloak
from apps.provedores.contratos import AcessoAutorizacao
from apps.provedores.excecoes import ProvedorIndisponivelError


def _atributo(dados: dict[str, Any], nome: str) -> str:
    """Obtém um atributo textual normalizado do provedor."""
    valor = (dados.get("attributes") or {}).get(nome, "")
    if isinstance(valor, list):
        valor = valor[0] if valor else ""
    return str(valor)


class ProvedorAutorizacaoKeycloak:
    """Lê as concessões por perfil sem combinar roles de um usuário."""

    def consultar(
        self, perfil: UUID, sistema: int = 1000
    ) -> list[AcessoAutorizacao]:
        """Consulta recursos e ações das permissões.

        Args:
            perfil: GUID original do grupo no CoreSSO.
            sistema: Sistema de origem; o contrato SGP utiliza 1000.

        Returns:
            Recursos com seus atributos e nomes das ações concedidas.
            As equivalências legadas são responsabilidade do consumidor.

        Raises:
            ProvedorIndisponivelError: Se a carga estiver incompleta, houver
                ambiguidade ou a configuração não corresponder ao modelo RBAC.
        """
        try:
            admin = obter_admin_keycloak(max_retries=0)
            return self._consultar(admin, perfil, sistema)
        except (
            KeycloakError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as erro:
            raise ProvedorIndisponivelError from erro

    def _consultar(
        self, admin: Any, perfil: UUID, sistema: int
    ) -> list[AcessoAutorizacao]:
        """Resolve o client, a role original e suas concessões explícitas."""
        clients = [
            client
            for client in admin.get_clients()
            if _atributo(client, "coresso_sis_id") == str(sistema)
        ]
        if len(clients) != 1:
            raise ValueError("Sistema sem client único.")
        client_id = clients[0]["id"]
        client = admin.get_client(client_id)
        if (
            not client.get("enabled", False)
            or not client.get("authorizationServicesEnabled", False)
            or _atributo(client, "identidade.authz.status") != "pronto"
        ):
            raise ValueError("Autorização sem carga concluída.")
        roles = [
            role
            for role in admin.get_client_roles(
                client_id, brief_representation=False
            )
            if _atributo(role, "coresso_gru_id").lower() == str(perfil)
        ]
        if not roles:
            return []
        if len(roles) != 1:
            raise ValueError("Perfil com roles ambíguas.")
        if _atributo(roles[0], "identidade.ativo") == "false":
            return []
        prefixo = f"identidade:acesso:{perfil}:"
        resultado: list[AcessoAutorizacao] = []
        for permissao in admin.get_client_authz_permissions(client_id):
            if permissao.get("name", "").startswith(prefixo):
                resultado.append(
                    self._acessos(admin, client_id, permissao, roles[0]["id"])
                )
        final = admin.get_client(client_id)
        if _atributo(
            final, "identidade.authz.status"
        ) != "pronto" or _atributo(
            final, "identidade.authz.versao"
        ) != _atributo(
            client, "identidade.authz.versao"
        ):
            raise ValueError("Autorizacao alterada durante a consulta.")
        return sorted(resultado, key=lambda acesso: acesso["recurso"]["id"])

    def _validar_politica(
        self, admin: Any, client: str, permissao: dict[str, Any], role_id: str
    ) -> None:
        """Exige uma concessão positiva ligada somente à role solicitada."""
        if (
            permissao.get("type") != "scope"
            or permissao.get("logic") != "POSITIVE"
        ):
            raise ValueError("Concessão fora do modelo RBAC.")
        associadas = admin.get_client_authz_permission_associated_policies(
            client, permissao["id"]
        )
        if len(associadas) != 1:
            raise ValueError("Concessão exige contexto adicional.")
        politica = admin.get_client_authz_policy(client, associadas[0]["id"])
        roles = json.loads(politica.get("config", {}).get("roles", "[]"))
        if (
            politica.get("type") != "role"
            or politica.get("logic") != "POSITIVE"
            or roles != [{"id": role_id, "required": True}]
        ):
            raise ValueError("Política não corresponde ao perfil.")

    def _acessos(
        self,
        admin: Any,
        client: str,
        permissao: dict[str, Any],
        role: str,
    ) -> AcessoAutorizacao:
        """Expõe o recurso e suas ações sem interpretar atributos legados."""
        self._validar_politica(admin, client, permissao, role)
        recursos = admin.get_client_authz_policy_resources(
            client, permissao["id"]
        )
        scopes = admin.get_client_authz_policy_scopes(client, permissao["id"])
        if len(recursos) != 1 or not scopes:
            raise ValueError("Concessão sem recurso ou ações.")
        recurso_id = recursos[0]["_id"]
        recurso = admin.get_client_authz_resource(client, recurso_id)
        acoes = [scope["name"] for scope in scopes]
        if any(not isinstance(acao, str) or not acao for acao in acoes):
            raise ValueError("Concessão com ações inválidas.")
        atributos = {
            nome: (
                [str(valor) for valor in valores]
                if isinstance(valores, list)
                else [str(valores)]
            )
            for nome, valores in (recurso.get("attributes") or {}).items()
        }
        return {
            "recurso": {"id": str(recurso_id), "atributos": atributos},
            "acoes": sorted(set(acoes)),
        }

    def atribuir_perfil(
        self,
        usuario_id: str,
        perfil: UUID,
        sistema: int = 1000,
    ) -> None:
        """Atribui uma client role quando ainda não estiver vinculada.

        Args:
            usuario_id: Identificador interno da conta no Keycloak.
            perfil: GUID original do perfil no CoreSSO.
            sistema: Código do sistema de origem.

        Raises:
            ProvedorIndisponivelError: Se a atribuição falhar.
        """
        self._alterar_vinculo_perfil(
            usuario_id,
            perfil,
            sistema,
            atribuir=True,
        )


    def remover_perfil(
        self,
        usuario_id: str,
        perfil: UUID,
        sistema: int = 1000,
    ) -> None:
        """Remove uma client role quando estiver vinculada à conta.

        Args:
            usuario_id: Identificador interno da conta no Keycloak.
            perfil: GUID original do perfil no CoreSSO.
            sistema: Código do sistema de origem.

        Raises:
            ProvedorIndisponivelError: Se a remoção falhar.
        """
        self._alterar_vinculo_perfil(
            usuario_id,
            perfil,
            sistema,
            atribuir=False,
        )


    def _alterar_vinculo_perfil(
        self,
        usuario_id: str,
        perfil: UUID,
        sistema: int,
        *,
        atribuir: bool,
    ) -> None:
        """Altera o vínculo entre uma conta e uma client role.

        Args:
            usuario_id: Identificador interno da conta no Keycloak.
            perfil: GUID original do perfil no CoreSSO.
            sistema: Código do sistema de origem.
            atribuir: Indica se o perfil deve ser atribuído ou removido.

        Raises:
            ProvedorIndisponivelError: Se o client ou a role não forem
                identificados de forma única, ou se a operação falhar.
        """
        sufixo = (
            (settings.KEYCLOAK_SUFIXO_CLIENT or "prod")
            .strip()
            .lower()
        )

        try:
            admin = obter_admin_keycloak(max_retries=0)

            clients = [
                client
                for client in admin.get_clients()
                if _atributo(client, "coresso_sis_id") == str(sistema)
                and str(client.get("clientId", ""))
                .lower()
                .endswith(f"-{sufixo}")
            ]

            if len(clients) != 1:
                raise ValueError("Sistema sem client único.")

            client_id = clients[0]["id"]

            roles = [
                role
                for role in admin.get_client_roles(
                    client_id,
                    brief_representation=False,
                )
                if _atributo(role, "coresso_gru_id").lower() == str(perfil)
            ]

            if len(roles) != 1:
                raise ValueError("Perfil sem role única.")

            role = roles[0]

            if _atributo(role, "coresso_sis_id") != str(sistema):
                raise ValueError("Role vinculada a outro sistema.")

            roles_atribuidas = admin.get_client_roles_of_user(
                usuario_id,
                client_id,
            )

            possui_perfil = any(
                atribuida["id"] == role["id"]
                for atribuida in roles_atribuidas
            )

            if possui_perfil == atribuir:
                return

            payload = [
                {
                    "id": role["id"],
                    "name": role["name"],
                }
            ]

            if atribuir:
                admin.assign_client_role(usuario_id, client_id, payload)
            else:
                admin.delete_client_roles_of_user(
                    usuario_id,
                    client_id,
                    payload,
                )

        except (
            KeycloakError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as erro:
            raise ProvedorIndisponivelError from erro
