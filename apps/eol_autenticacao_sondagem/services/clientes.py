"""Cliente de emissão do pacote de acesso da Sondagem."""

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from django.conf import settings

from apps.core.api_clients import get_api_client
from apps.provedores.contratos import AcessoAutorizacao, UsuarioIdentidade


class ConsultaServicoError(Exception):
    """A dependência falhou ou retornou uma resposta incompatível."""


class TempoLimiteConsultaError(ConsultaServicoError):
    """A consulta ao microsserviço excedeu o tempo limite."""


class ContaInvalidaError(Exception):
    """A conta não foi confirmada na emissão."""


@dataclass(frozen=True, slots=True)
class DadosAcessoSondagem:
    """Dados de acesso emitidos pelo ms-token."""

    token: str
    data_expiracao_token: datetime
    permissoes: list[int]


def emitir_token_sondagem(
    login: str,
    conta: UsuarioIdentidade,
    perfil: UUID,
    acessos: list[AcessoAutorizacao],
) -> DadosAcessoSondagem:
    """Envia as concessões e recebe o pacote assinado pelo ms-token.

    Args:
        login: Login que será incluído no token.
        conta: Conta consultada no provedor de identidade.
        perfil: Identificador do perfil solicitado.
        acessos: Recursos e ações concedidos ao perfil.

    Returns:
        JWT, data de expiração com fuso horário e códigos de permissão
        devolvidos pelo ms-token.

    Raises:
        ContaInvalidaError: Se o ms-token recusar a conta na confirmação.
        TempoLimiteConsultaError: Se a requisição ao ms-token expirar.
        ConsultaServicoError: Se a comunicação falhar ou o ms-token
            devolver uma resposta incompatível com o contrato.
    """
    prefixo = (
        "/api/v1"
        if urlsplit(settings.TOKEN_MS_URL).path.rstrip("/")
        else "/identidade-token/api/v1"
    )
    try:
        resposta = get_api_client("token").post(
            f"{prefixo}/token/sondagem/",
            payload={
                "id_conta": conta.id,
                "login": login,
                "nome": conta.nome,
                "rf": conta.rf or "",
                "perfil": str(perfil),
                "acessos": acessos,
            },
            tentativa_unica=True,
        )
    except httpx.TimeoutException as erro:
        raise TempoLimiteConsultaError("token") from erro
    except (httpx.HTTPError, httpx.InvalidURL) as erro:
        raise ConsultaServicoError("token") from erro

    if resposta.status_code not in (200, 422):
        raise ConsultaServicoError("token")
    try:
        dados = resposta.json()
        if not isinstance(dados, dict):
            raise ConsultaServicoError("token")
        if resposta.status_code == 422:
            if dados.get("codigo") == "conta_invalida":
                raise ContaInvalidaError
            raise ConsultaServicoError("token")
        token = dados["token"]
        permissoes = dados["permissoes"]
        expiracao = datetime.fromisoformat(dados["dataExpiracaoToken"])
    except (ValueError, TypeError, KeyError) as erro:
        raise ConsultaServicoError("token") from erro
    if (
        not isinstance(token, str)
        or not token.strip()
        or expiracao.tzinfo is None
        or not isinstance(permissoes, list)
        or any(type(codigo) is not int for codigo in permissoes)
    ):
        raise ConsultaServicoError("token")
    return DadosAcessoSondagem(token, expiracao, permissoes)
