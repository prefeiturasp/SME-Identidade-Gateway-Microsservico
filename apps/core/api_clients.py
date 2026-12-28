"""Clientes HTTP das APIs de domínio."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

import httpx
from django.conf import settings

from apps.core.http_client import ServiceClient

DomainName = Literal[
    "token",
    "auditoria",
    "abrangencia",
    "professores",
]

_CLIENTS: dict[DomainName, ServiceClient] = {}


class ConsultaServicoError(Exception):
    """A dependência falhou ou retornou uma resposta incompatível."""


class TempoLimiteConsultaError(ConsultaServicoError):
    """A consulta ao microsserviço excedeu o tempo limite."""


def consultar(
    dominio: DomainName,
    caminho: str,
    params: dict[str, str | int | list[int]],
) -> httpx.Response:
    """Executa uma consulta GET pelo cliente HTTP do domínio.

    Args:
        dominio: Domínio que identifica o microsserviço de destino.
        caminho: Caminho relativo ou URL da API consultada.
        params: Parâmetros enviados na query string da requisição.

    Returns:
        Resposta HTTP do microsserviço, com o status e o corpo recebidos.

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se houver outra falha de comunicação ou a
            URL da consulta for inválida.
    """
    try:
        return get_api_client(dominio).get(caminho, params=params)
    except httpx.TimeoutException as erro:
        raise TempoLimiteConsultaError(dominio) from erro
    except (httpx.HTTPError, httpx.InvalidURL) as erro:
        raise ConsultaServicoError(dominio) from erro


def ler_json(resposta: httpx.Response, dominio: DomainName) -> object:
    """Decodifica o corpo JSON recebido do microsserviço.

    Args:
        resposta: Resposta HTTP cujo corpo será decodificado.
        dominio: Domínio da dependência, usado para identificar a origem
            de uma falha na leitura.

    Returns:
        Valor JSON convertido para o tipo correspondente em Python.

    Raises:
        ConsultaServicoError: Se o corpo da resposta não for JSON válido.
    """
    try:
        return resposta.json()
    except ValueError as erro:
        raise ConsultaServicoError(dominio) from erro


def get_api_client(domain: DomainName) -> ServiceClient:
    """Retorna o cliente HTTP cacheado para a API de um domínio."""
    client = _CLIENTS.get(domain)
    if client is None:
        client = _client_factories()[domain]()
        _CLIENTS[domain] = client
    return client


def close_api_clients() -> None:
    """Fecha todos os clientes HTTP cacheados."""
    for client in _CLIENTS.values():
        client.close()
    _CLIENTS.clear()


def _client_factories() -> dict[DomainName, Callable[[], ServiceClient]]:
    """Monta factories com as configurações atuais do Django."""
    return {
        "token": lambda: ServiceClient(
            base_url=settings.TOKEN_MS_URL,
            dominio="token",
            api_key=settings.API_KEY_TOKEN_MS,
            api_key_header=settings.API_KEY_TOKEN_MS_HEADER,
        ),
        "auditoria": lambda: ServiceClient(
            base_url=settings.AUDIT_MS_URL,
            dominio="auditoria",
            api_key=settings.API_KEY_AUDIT_MS,
            api_key_header=settings.API_KEY_AUDIT_MS_HEADER,
        ),
        "abrangencia": lambda: ServiceClient(
            base_url=settings.ABRANGENCIA_MS_URL,
            dominio="abrangencia",
            api_key=settings.API_KEY_ABRANGENCIA_MS,
            api_key_header="X-API-Key",
        ),
        "professores": lambda: ServiceClient(
            base_url=settings.PROFESSORES_MS_URL,
            dominio="professores",
            api_key=settings.API_KEY_PROFESSORES_MS,
            api_key_header=settings.API_KEY_PROFESSORES_MS_HEADER,
        ),
    }
