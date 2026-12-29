"""Cliente dos resumos cadastrais do MS Professores."""

import re
from dataclasses import dataclass

from apps.core.api_clients import (
    ConsultaServicoError,
    consultar,
    ler_json,
)

_RESUMO_RF = "/api/v1/professores/servidores/resumo/"
_RESUMO_CPF = "/api/v1/funcionarios/resumo/"
_CPF = re.compile(r"\d{11}", re.ASCII)


@dataclass(frozen=True, slots=True)
class VinculoResumoSGP:
    """Dados cadastrais e tipo de escola de um vínculo retornado."""

    nome: str | None
    cpf: str | None
    tipo_escola: int


def buscar_vinculos_resumo(
    login: str, *, por_cpf: bool
) -> list[VinculoResumoSGP]:
    """Consulta e valida os vínculos cadastrais no MS Professores.

    Args:
        login: Identificador a consultar por RF ou CPF, com os zeros à
            esquerda preservados.
        por_cpf: Usa o resumo de funcionários externos quando True e o
            resumo de servidores por RF quando False.

    Returns:
        Vínculos normalizados na ordem da resposta do microsserviço, ou
        uma lista vazia quando a consulta não encontra vínculos.

    Raises:
        TempoLimiteConsultaError: Se a consulta exceder o tempo limite.
        ConsultaServicoError: Se houver falha de comunicação, resposta
            diferente de HTTP 200, dados inválidos ou divergência entre
            o identificador consultado e os dados retornados.
    """
    caminho = _RESUMO_CPF if por_cpf else _RESUMO_RF
    parametro = "cpf" if por_cpf else "codigo_rf"
    resposta = consultar("professores", caminho, {parametro: login})
    if resposta.status_code != 200:
        raise ConsultaServicoError("professores")

    dados = ler_json(resposta, "professores")
    if not isinstance(dados, list):
        raise ConsultaServicoError("professores")
    return [_ler_vinculo(item, login, por_cpf=por_cpf) for item in dados]


def _ler_vinculo(
    dados: object, login: str, *, por_cpf: bool
) -> VinculoResumoSGP:
    """Valida os campos necessários ao provisionamento."""
    if not isinstance(dados, dict):
        raise ConsultaServicoError("professores")
    try:
        rf = dados["Rf"]
        cpf = dados["Cpf"]
        nome = dados["Nome"]
        tipo_escola = dados["TipoEscola"]
    except KeyError as erro:
        raise ConsultaServicoError("professores") from erro

    if rf != (None if por_cpf else login):
        raise ConsultaServicoError("professores")
    if nome is not None and not isinstance(nome, str):
        raise ConsultaServicoError("professores")
    if tipo_escola is not None and (
        not isinstance(tipo_escola, int) or isinstance(tipo_escola, bool)
    ):
        raise ConsultaServicoError("professores")

    return VinculoResumoSGP(
        nome=(nome or "").strip() or None,
        cpf=_normalizar_cpf(cpf, login, por_cpf=por_cpf),
        tipo_escola=tipo_escola or 0,
    )


def _normalizar_cpf(cpf: object, login: str, *, por_cpf: bool) -> str | None:
    """Normaliza o CPF e valida a correspondência em consultas por CPF."""
    if cpf is None:
        return None
    if not isinstance(cpf, str):
        raise ConsultaServicoError("professores")

    cpf = cpf.strip()
    if not cpf:
        return None

    cpf = cpf.replace(".", "").replace("-", "")
    if not _CPF.fullmatch(cpf) or (por_cpf and cpf != login):
        raise ConsultaServicoError("professores")
    return cpf
