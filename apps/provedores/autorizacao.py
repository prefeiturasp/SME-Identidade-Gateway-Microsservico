"""Consulta administrativa das concessões estáticas por perfil no Keycloak."""

import json
from typing import Any
from uuid import UUID

from keycloak.exceptions import KeycloakError

from apps.autenticacao.keycloak_admin import obter_admin_keycloak
from apps.provedores.excecoes import ProvedorIndisponivelError

ACOES = {"consultar": 1, "inserir": 2, "excluir": 3, "alterar": 4}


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
    ) -> list[dict[str, int]]:
        """Consulta módulo e ação das permissões administradas pelo ETL.

        Args:
            perfil: GUID original do grupo no CoreSSO.
            sistema: Sistema de origem; o contrato SGP utiliza 1000.

        Returns:
            Pares únicos de módulo e ação dos módulos sem pai.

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
    ) -> list[dict[str, int]]:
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
        resultado: set[tuple[int, int]] = set()
        for permissao in admin.get_client_authz_permissions(client_id):
            if permissao.get("name", "").startswith(prefixo):
                resultado.update(
                    self._acessos(
                        admin, client_id, permissao, roles[0]["id"], sistema
                    )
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
        return [
            {"modulo_id": modulo, "acao": acao}
            for modulo, acao in sorted(resultado)
        ]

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
        sistema: int,
    ) -> set[tuple[int, int]]:
        """Seleciona recursos do sistema e traduz scopes em ações neutras."""
        self._validar_politica(admin, client, permissao, role)
        recursos = admin.get_client_authz_policy_resources(
            client, permissao["id"]
        )
        scopes = admin.get_client_authz_policy_scopes(client, permissao["id"])
        if len(recursos) != 1 or not scopes:
            raise ValueError("Concessão sem recurso ou ações.")
        recurso = admin.get_client_authz_resource(client, recursos[0]["_id"])
        if _atributo(recurso, "coresso_sis_id") != str(sistema):
            raise ValueError("Recurso de outro sistema.")
        if _atributo(recurso, "modulo_raiz") != "true":
            return set()
        modulo = int(_atributo(recurso, "coresso_mod_id"))
        return {(modulo, ACOES[scope["name"]]) for scope in scopes}
