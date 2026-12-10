"""Consultas aos microsserviços usadas na autenticação EOL."""

import re
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

import httpx
from django.conf import settings

from apps.core.api_clients import DomainName, get_api_client

_BUSCAR_USUARIO_EOL = "/api/v1/professores/servidores/buscar-usuario-eol/"
_FORMATO_CPF = re.compile(r"\d{11}", re.ASCII)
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


def _eh_inteiro_json(valor: object) -> bool:
    """Reconhece inteiros e exclui os booleanos do JSON."""
    return isinstance(valor, int) and not isinstance(valor, bool)


def _parametro_consulta_eol(identificador: str, por_cpf: bool) -> str | None:
    """Retorna o parâmetro de busca para um identificador válido."""
    if por_cpf:
        return "cpf" if _FORMATO_CPF.fullmatch(identificador) else None
    return "codigo_rf" if 1 <= len(identificador) <= 7 else None


def _texto_usuario_eol(valor: object) -> str:
    """Lê um campo de texto do cadastro EOL, tratando nulo como vazio."""
    if valor is None:
        return ""
    if not isinstance(valor, str):
        raise ConsultaServicoError("professores")
    return valor.strip()


def _ler_usuario_eol(resposta: httpx.Response) -> DadosUsuarioEol:
    """Valida e normaliza os campos do cadastro retornado pelo EOL."""
    dados = _ler_json(resposta, "professores")
    if not isinstance(dados, dict):
        raise ConsultaServicoError("professores")

    rf = _texto_usuario_eol(dados.get("CodigoRf"))
    cpf = _texto_usuario_eol(dados.get("Cpf"))
    nome = _texto_usuario_eol(dados.get("Nome"))
    return DadosUsuarioEol(
        rf=rf or None,
        cpf=cpf.replace(".", "").replace("-", "") or None,
        nome=" ".join(nome.split()) or None,
    )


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
    parametro = _parametro_consulta_eol(identificador, por_cpf)
    if parametro is None:
        return None

    resposta = _consultar(
        "professores", _BUSCAR_USUARIO_EOL, {parametro: identificador}
    )
    if resposta.status_code == 204:
        return None
    if resposta.status_code != 200:
        raise ConsultaServicoError("professores")

    usuario = _ler_usuario_eol(resposta)
    identificador_retornado = usuario.cpf if por_cpf else usuario.rf
    if identificador_retornado != identificador:
        raise ConsultaServicoError("professores")
    return usuario


def possui_contrato_externo_ativo(
    cpf: str, funcoes_externas: list[int]
) -> bool:
    """Verifica se o CPF tem contrato externo ativo em uma função elegível.

    Args:
        cpf: CPF do usuário, com 11 dígitos ASCII e sem pontuação.
        funcoes_externas: Lista de códigos elegíveis obtidos no MS Token.

    Returns:
        True se houver ao menos um contrato elegível. Retorna False se o
        CPF for inválido, se não houver funções elegíveis ou se a lista de
        contratos estiver vazia.

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se a requisição falhar, o status HTTP for
            diferente de 200 ou a resposta for inválida, inclusive se algum
            contrato tiver CPF divergente ou função fora do filtro.
    """
    if not _FORMATO_CPF.fullmatch(cpf) or not funcoes_externas:
        return False

    caminho = f"/api/v1/funcionarios/{cpf}/contratos-externos-ativos/"
    resposta = _consultar(
        "professores", caminho, {"cd_funcao_externa": funcoes_externas}
    )
    if resposta.status_code != 200:
        raise ConsultaServicoError("professores")

    contratos = _ler_json(resposta, "professores")
    if not isinstance(contratos, list) or any(
        not isinstance(contrato, dict)
        or contrato.get("cpf") != cpf
        or not _eh_inteiro_json(contrato.get("funcao"))
        or contrato["funcao"] not in funcoes_externas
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
        or not _eh_inteiro_json(perfil.get("sistema_id"))
        for perfil in perfis
    ):
        raise ConsultaServicoError("token")
    return any(perfil["sistema_id"] == sistema_id for perfil in perfis)


def obter_funcoes_externas() -> list[int]:
    """Consulta os códigos de funções externas vinculadas no MS Token.

    Returns:
        Lista de códigos inteiros, únicos e ordenados. Retorna uma lista
        vazia se nenhuma função externa estiver vinculada.

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se houver falha de transporte, status HTTP
            diferente de 200 ou resposta fora do formato esperado.
    """
    url = f"{settings.TOKEN_MS_URL}/api/v1/autorizacao-sgp/grupos-funcoes-externas/"  # noqa: E501

    resposta = _consultar("token", url, {})

    if resposta.status_code != 200:
        raise ConsultaServicoError("token")

    dados = _ler_json(resposta, "token")

    if not isinstance(dados, list) or any(
        not isinstance(item, dict)
        or not _eh_inteiro_json(item.get("funcao_externa_codigo"))
        for item in dados
    ):
        raise ConsultaServicoError("token")

    return sorted({item["funcao_externa_codigo"] for item in dados})
