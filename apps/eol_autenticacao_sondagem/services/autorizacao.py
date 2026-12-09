"""Consulta dos dados de acesso da Sondagem."""

from typing import Literal
from uuid import UUID

from apps.eol_autenticacao_sondagem.services import clientes
from apps.provedores.excecoes import (
    ProvedorIndisponivelError,
    TempoLimiteProvedorError,
)
from apps.provedores.fabrica import (
    obter_provedor_autorizacao,
    obter_provedor_identidade,
)


class AutorizacaoError(Exception):
    """Impede a autorização pelo motivo informado."""

    def __init__(
        self,
        motivo: Literal["usuario_nao_encontrado", "integracao", "timeout"],
    ) -> None:
        self.motivo = motivo
        super().__init__(motivo)


def autorizar_usuario_sondagem(
    login: str, perfil: UUID
) -> clientes.DadosAcessoSondagem:
    """Consulta a conta e as concessões do perfil e solicita a emissão.

    Args:
        login: Login cadastrado no provedor de identidade.
        perfil: Identificador do perfil cujas concessões serão consultadas.

    Returns:
        Token emitido pelo ms-token, data de expiração e códigos de
        permissão da Sondagem.

    Raises:
        AutorizacaoError: Se a conta estiver ausente ou inativa, o ms-token
            recusar a conta ou uma das integrações falhar ou exceder o prazo.
    """
    try:
        conta = obter_provedor_identidade().buscar_usuario_compatibilidade(
            login
        )
        if conta is None or not conta.ativo:
            raise AutorizacaoError("usuario_nao_encontrado")
        acessos = obter_provedor_autorizacao().consultar(perfil)
        return clientes.emitir_token_sondagem(login, conta, perfil, acessos)
    except clientes.ContaInvalidaError as erro:
        raise AutorizacaoError("usuario_nao_encontrado") from erro
    except (
        clientes.TempoLimiteConsultaError,
        TempoLimiteProvedorError,
    ) as erro:
        raise AutorizacaoError("timeout") from erro
    except (clientes.ConsultaServicoError, ProvedorIndisponivelError) as erro:
        raise AutorizacaoError("integracao") from erro
