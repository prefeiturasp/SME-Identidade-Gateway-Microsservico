"""Consulta e provisionamento de usuários para o resumo do SGP."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from apps.core.api_clients import (
    ConsultaServicoError,
    TempoLimiteConsultaError,
)
from apps.eol_autenticacao.services.autenticacao import eh_candidato_externo
from apps.eol_autenticacao_sgp.services import clientes
from apps.provedores.contratos import UsuarioIdentidadeCompatibilidade
from apps.provedores.excecoes import (
    ContaJaExisteError,
    ProvedorIndisponivelError,
    TempoLimiteProvedorError,
)
from apps.provedores.fabrica import obter_provedor_identidade

_TIPOS_ESCOLA = frozenset({0, 1, 2, 3, 4, 11, 12, 16, 17, 20, 28, 31, 32, 33})
_TIPOS_ESCOLA_EMEI = frozenset({2, 17})

MotivoFalha = Literal["timeout", "integracao"]


@dataclass(frozen=True, slots=True)
class ResumoUsuarioSGP:
    """Dados expostos pelo contrato legado de resumo."""

    id: UUID
    nome: str
    numeroDocumento: str | None
    login: str


class ObterResumoError(Exception):
    """Indica o motivo pelo qual a consulta de resumo falhou."""

    def __init__(self, motivo: MotivoFalha) -> None:
        """Registra o motivo da falha na consulta.

        Args:
            motivo: Código que identifica a causa da falha.

        Returns:
            None.

        Raises:
            Nenhuma exceção de domínio durante a inicialização.
        """
        self.motivo = motivo
        super().__init__(motivo)


def _selecionar_vinculo(
    vinculos: list[clientes.VinculoResumoSGP],
) -> clientes.VinculoResumoSGP | None:
    """Seleciona o vínculo pela prioridade de tipos de escola do legado."""
    elegiveis = [
        item for item in vinculos if item.tipo_escola in _TIPOS_ESCOLA
    ]
    if not elegiveis:
        return None
    if len({item.cpf for item in elegiveis if item.cpf}) > 1:
        raise ObterResumoError("integracao")

    primeiro = elegiveis[0]
    if primeiro.cpf:
        return primeiro
    return next(
        (item for item in elegiveis if item.tipo_escola in _TIPOS_ESCOLA_EMEI),
        None,
    )


def _obter_id_coresso(conta: UsuarioIdentidadeCompatibilidade) -> UUID:
    """Valida e retorna o UUID de compatibilidade da conta com o CoreSSO."""
    try:
        identificador = UUID((conta.id_coresso or "").strip())
    except ValueError as erro:
        raise ObterResumoError("integracao") from erro
    if not identificador.int:
        raise ObterResumoError("integracao")
    return identificador


class ConsultaUsuarioSGPService:
    """Obtém o resumo da conta e provisiona usuários elegíveis."""

    def obter_resumo_usuario(self, login: str) -> ResumoUsuarioSGP | None:
        """Obtém o resumo pelo login e provisiona uma conta elegível.

        Retorna os dados do provedor para uma conta existente. Para uma
        conta nova, usa o UUID gerado na criação, o login informado e os
        dados do vínculo cadastral no MS Professores.

        Args:
            login: Login da conta. Na consulta funcional, uma sequência
                de mais de sete dígitos é pesquisada como CPF e os demais
                valores são pesquisados como RF.

        Returns:
            Resumo legado com UUID de compatibilidade com o CoreSSO, nome,
            documento e login da conta, ou None quando não houver conta
            nem vínculo elegível com CPF.

        Raises:
            ObterResumoError: Se a consulta ou criação exceder o prazo
                (timeout), ou houver falha de comunicação, conflito de
                criação ou dados inválidos (integracao).
        """
        try:
            provedor = obter_provedor_identidade()
            conta = provedor.buscar_usuario_compatibilidade(login=login)
            if conta is not None:
                return ResumoUsuarioSGP(
                    id=_obter_id_coresso(conta),
                    nome=conta.nome,
                    numeroDocumento=conta.cpf,
                    login=conta.login,
                )

            por_cpf = eh_candidato_externo(login)
            vinculo = _selecionar_vinculo(
                clientes.buscar_vinculos_resumo(login, por_cpf=por_cpf)
            )
            if vinculo is None or not vinculo.cpf:
                return None
            if not vinculo.nome:
                raise ObterResumoError("integracao")

            conta = provedor.criar_usuario(
                login=login,
                senha=None,
                nome=vinculo.nome,
                email=None,
                rf=None if por_cpf else login,
                cpf=vinculo.cpf,
            )
            return ResumoUsuarioSGP(
                id=_obter_id_coresso(conta),
                nome=vinculo.nome,
                numeroDocumento=vinculo.cpf,
                login=login,
            )
        except (TempoLimiteConsultaError, TempoLimiteProvedorError) as erro:
            raise ObterResumoError("timeout") from erro
        except (
            ConsultaServicoError,
            ContaJaExisteError,
            ProvedorIndisponivelError,
        ) as erro:
            raise ObterResumoError("integracao") from erro
