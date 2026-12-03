"""Consultas aos microsserviços usadas na autenticação EOL."""

import re
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

import httpx
from django.conf import settings

from apps.core.api_clients import DomainName, get_api_client

_FUNCIONARIOS = "/api/v1/professores/funcionarios"
_FUNCOES_EXTERNAS = (1, 2, 3, 7, 18, 33, 48, 49, 51)
_PROJECAO_AUSENTE = "Projeção de usuário não encontrada."

@dataclass(frozen=True, slots=True)
class DadosUsuarioEol:
    """Cadastro de servidor necessário para o primeiro acesso."""

    rf: str
    cpf: str
    nome: str
    email: str | None


class ConsultaServicoError(Exception):
    """A dependência falhou ou retornou uma resposta incompatível."""


class TempoLimiteConsultaError(ConsultaServicoError):
    """A consulta ao microsserviço excedeu o tempo limite."""


def _consultar(
    dominio: DomainName,
    caminho: str,
    params: dict[str, int | list[int]] | None = None,
) -> httpx.Response:
    """Executa a consulta e converte falhas de transporte."""
    try:
        return get_api_client(dominio).get(caminho, params=params)
    except httpx.TimeoutException as erro:
        raise TempoLimiteConsultaError(dominio) from erro
    except (httpx.HTTPError, httpx.InvalidURL) as erro:
        raise ConsultaServicoError(dominio) from erro


def _ler_json(resposta: httpx.Response, dominio: DomainName) -> object:
    """Lê o corpo JSON recebido da dependência."""
    try:
        return resposta.json()
    except ValueError as erro:
        raise ConsultaServicoError(dominio) from erro


def obter_nome_eol(
    codigo_rf: str, candidato_externo: bool = False
) -> str | None:
    """Retorna o nome no EOL pelo RF ou pelo CPF do candidato externo."""
    rota = "funcionario-externo" if candidato_externo else "nome-usuario-eol"
    caminho = f"{_FUNCIONARIOS}/{rota}/{quote(codigo_rf, safe='')}/"
    resposta = _consultar("professores", caminho)
    if resposta.status_code in (204, 404):
        return None
    if resposta.status_code != 200:
        raise ConsultaServicoError("professores")

    if candidato_externo:
        contratos = _ler_json(resposta, "professores")
        if not isinstance(contratos, list):
            raise ConsultaServicoError("professores")
        if not contratos:
            return None
        contrato = contratos[0]
        if not isinstance(contrato, dict):
            raise ConsultaServicoError("professores")
        nome = contrato.get("nome_pessoa")
        if not isinstance(nome, str):
            raise ConsultaServicoError("professores")
        return nome

    tipo = resposta.headers.get("Content-Type", "").split(";", 1)[0]
    if tipo.strip().lower() != "text/plain":
        raise ConsultaServicoError("professores")
    return resposta.text


def possui_contrato_externo_ativo(cpf: str) -> bool:
    """Verifica se o CPF tem contrato externo ativo em uma função elegível."""
    if len(cpf) != 11 or not cpf.isascii() or not cpf.isdecimal():
        return False

    caminho = f"/api/v1/funcionarios/{cpf}/contratos-externos-ativos/"
    resposta = _consultar(
        "professores", caminho, {"cd_funcao_externa": list(_FUNCOES_EXTERNAS)}
    )
    if resposta.status_code != 200:
        raise ConsultaServicoError("professores")

    contratos = _ler_json(resposta, "professores")
    if not isinstance(contratos, list) or any(
        not isinstance(contrato, dict)
        or contrato.get("cpf") != cpf
        or type(contrato.get("funcao")) is not int
        or contrato["funcao"] not in _FUNCOES_EXTERNAS
        for contrato in contratos
    ):
        raise ConsultaServicoError("professores")
    return bool(contratos)


def possui_perfil_no_sistema(usuario_id: str, sistema_id: int) -> bool:
    """Verifica se a projeção tem perfil no sistema consultado.

    A resposta específica do MS Token para uma projeção ausente indica
    que o usuário não tem perfis projetados.
    """
    prefixo = (
        "/api/v1"
        if urlsplit(settings.TOKEN_MS_URL).path.rstrip("/")
        else "/identidade-token/api/v1"
    )
    caminho = f"{prefixo}/perfis/{quote(usuario_id, safe='')}/"
    resposta = _consultar("token", caminho, {"sistema_id": sistema_id})
    if resposta.status_code not in (200, 400):
        raise ConsultaServicoError("token")
    dados = _ler_json(resposta, "token")
    if not isinstance(dados, dict):
        raise ConsultaServicoError("token")
    if resposta.status_code == 400:
        if dados.get("detail") == _PROJECAO_AUSENTE:
            return False
        raise ConsultaServicoError("token")
    perfis = dados.get("perfis")
    if not isinstance(perfis, list) or any(
        not isinstance(perfil, dict)
        or type(perfil.get("sistema_id")) is not int
        for perfil in perfis
    ):
        raise ConsultaServicoError("token")
    return any(perfil["sistema_id"] == sistema_id for perfil in perfis)


def obter_usuario_eol(codigo_rf: str) -> DadosUsuarioEol | None:
    """Consulta o cadastro de servidor no MS Professores para provisionamento.

    Args:
        codigo_rf: Registro funcional a consultar em Professores.

    Returns:
        Cadastro validado ou None.(Flag ou campos vazios).

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se a consulta ou o contrato de dados falhar.
    """
    caminho = f"{_FUNCIONARIOS}/DadosSigpae/{quote(codigo_rf, safe='')}/"
    resposta = _consultar("professores", caminho)

    if resposta.status_code in (204, 404, 601):
        return None
    if resposta.status_code != 200:
        raise ConsultaServicoError("professores")
    dados = _ler_json(resposta, "professores")
    if not isinstance(dados, dict):
        raise ConsultaServicoError("professores")
    if dados.get("inexistente_eol") is True:
        return None

    rf = dados.get("rf")
    cpf = dados.get("cpf")
    nome = dados.get("nome")
    email = dados.get("email")
    if (
        dados.get("inexistente_eol") is not False
        or not isinstance(rf, str)
        or rf.strip() != codigo_rf
        or not isinstance(cpf, str)
        or not isinstance(nome, str)
        or not nome.strip()
        or (email is not None and not isinstance(email, str))
    ):
        raise ConsultaServicoError("professores")
    return DadosUsuarioEol(
        rf=codigo_rf,
        cpf=cpf.strip().replace(".", "").replace("-", ""),
        nome=" ".join(nome.split()),
        email=(email or "").strip() or None,
    )
