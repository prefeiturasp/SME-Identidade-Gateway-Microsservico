"""Consultas aos microsserviços usadas na autenticação sondagem EOL."""

from urllib.parse import urlsplit

import httpx
from django.conf import settings

from apps.core.api_clients import DomainName, get_api_client


class ConsultaServicoError(Exception):
    """A dependência falhou ou retornou uma resposta incompatível."""

class TempoLimiteConsultaError(ConsultaServicoError):
    """A consulta ao microsserviço excedeu o tempo limite."""

def _postar(
    dominio: DomainName,
    caminho: str,
    payload: dict[str, int | list[int]] | None = None,
) -> httpx.Response:
    """Executa a consulta post e converte falhas de transporte."""
    try:
        return get_api_client(dominio).post(caminho, payload=payload)
    except httpx.TimeoutException as erro:
        raise TempoLimiteConsultaError(dominio) from erro
    except (httpx.HTTPError, httpx.InvalidURL) as erro:
        raise ConsultaServicoError(dominio) from erro

def busca_permissoes_sondagem_no_sistema(acessos: list) -> list[int]:
    """Traduz as concessões do perfil em permissões da Sondagem.

    Args:
        acessos: Concessões por recurso e ações ou por módulo e ação.

    Returns:
        Lista de códigos de permissão, vazia quando não há correspondências.

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se a consulta ou o contrato de dados falhar.
    """
    prefixo = (
        "/api/v1"
        if urlsplit(settings.TOKEN_MS_URL).path.rstrip("/")
        else "/identidade-token/api/v1"
    )
    caminho = f"{prefixo}/autorizacao-sgp/permissoes/sondagem/traduzir/"
    resposta = _postar(
        "token",
        caminho=caminho,
        payload={
            "acessos": acessos
            }
        )

    if resposta.status_code != 200:
        raise ConsultaServicoError("token")
    try:
        permissoes = resposta.json()
    except ValueError as erro:
        raise ConsultaServicoError("token") from erro
    if not isinstance(permissoes, list) or any(
        type(codigo) is not int for codigo in permissoes
    ):
        raise ConsultaServicoError("token")
    return permissoes

