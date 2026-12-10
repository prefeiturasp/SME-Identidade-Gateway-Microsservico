"""Consultas aos microsserviços usadas na autenticação EOL."""

from dataclasses import dataclass
from urllib.parse import quote, urlsplit

import httpx
from django.conf import settings

from apps.core.api_clients import DomainName, get_api_client

_BUSCAR_USUARIO_EOL = "/api/v1/professores/servidores/buscar-usuario-eol/"
_FUNCOES_EXTERNAS = (1, 2, 3, 7, 18, 33, 48, 49, 51)
_PROJECAO_AUSENTE = "Projeção de usuário não encontrada."


@dataclass(frozen=True, slots=True)
class DadosUsuarioEol:
    """Dados cadastrais usados na autenticação."""

    rf: str | None
    cpf: str | None
    nome: str | None


class ConsultaServicoError(Exception):
    """A dependência falhou ou retornou uma resposta incompatível."""


class TempoLimiteConsultaError(ConsultaServicoError):
    """A consulta ao microsserviço excedeu o tempo limite."""


def _consultar(
    dominio: DomainName,
    caminho: str,
    params: dict[str, str | int | list[int]],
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


def obter_usuario_eol(
    identificador: str, *, por_cpf: bool = False
) -> DadosUsuarioEol | None:
    """Consulta os dados do usuário EOL pelo RF ou CPF.

    Args:
        identificador: RF de 1 a 7 caracteres ou CPF de 11 dígitos ASCII.
        por_cpf: Se True, consulta pelo CPF. Por padrão, consulta pelo RF.

    Returns:
        DadosUsuarioEol com RF, CPF e nome normalizados, ou None se o
        identificador tiver formato inválido ou o serviço responder
        com HTTP 204.

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se houver falha de transporte, status HTTP
            inesperado, corpo de resposta inválido ou divergência entre o
            identificador retornado e o consultado.
    """
    if por_cpf:
        if (
            len(identificador) != 11
            or not identificador.isascii()
            or not identificador.isdecimal()
        ):
            return None
        parametro = "cpf"
    else:
        if not identificador or len(identificador) > 7:
            return None
        parametro = "codigo_rf"

    resposta = _consultar(
        "professores", _BUSCAR_USUARIO_EOL, {parametro: identificador}
    )
    if resposta.status_code == 204:
        return None
    if resposta.status_code != 200:
        raise ConsultaServicoError("professores")

    dados = _ler_json(resposta, "professores")
    if not isinstance(dados, dict):
        raise ConsultaServicoError("professores")
    rf = dados.get("CodigoRf")
    cpf = dados.get("Cpf")
    nome = dados.get("Nome")
    if (
        (rf is not None and not isinstance(rf, str))
        or (cpf is not None and not isinstance(cpf, str))
        or (nome is not None and not isinstance(nome, str))
    ):
        raise ConsultaServicoError("professores")

    rf = (rf or "").strip() or None
    cpf = (cpf or "").strip().replace(".", "").replace("-", "") or None
    if (cpf if por_cpf else rf) != identificador:
        raise ConsultaServicoError("professores")

    return DadosUsuarioEol(
        rf=rf,
        cpf=cpf,
        nome=" ".join((nome or "").split()) or None,
    )


def possui_contrato_externo_ativo(cpf: str) -> bool:
    """Verifica se o CPF tem contrato externo ativo em uma função elegível.

    Args:
        cpf: CPF do usuário, com 11 dígitos ASCII e sem pontuação.

    Returns:
        True se houver ao menos um contrato elegível. Retorna False se o
        formato do CPF for inválido ou se a lista de contratos estiver vazia.

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se a requisição falhar, o status HTTP for
            diferente de 200 ou a resposta for inválida, inclusive se algum
            contrato tiver CPF divergente ou função fora do filtro.
    """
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

    Args:
        usuario_id: Identificador do usuário usado na consulta ao MS Token.
        sistema_id: Identificador do sistema em que se procura o perfil.

    Returns:
        True se algum perfil pertencer ao sistema. Retorna False se nenhum
        perfil corresponder ou se o MS Token responder com HTTP 400 indicando
        que a projeção do usuário está ausente.

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se a requisição falhar, o status HTTP for
            inesperado, o HTTP 400 tiver outro motivo ou a resposta contiver
            JSON inválido ou dados fora do formato esperado.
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
