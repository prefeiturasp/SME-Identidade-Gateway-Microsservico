"""Regras de autenticação sem senha para contas existentes."""

from apps.eol_autenticacao.services import clientes
from apps.eol_autenticacao.services.autenticacao import (
    AutenticacaoError,
    DadosAutenticacao,
    consultar_dados_conta,
    eh_candidato_externo,
)
from apps.provedores.contratos import (
    ProvedorIdentidade,
    UsuarioIdentidadeCompatibilidade,
)
from apps.provedores.excecoes import (
    AlteracaoNomeRejeitadaError,
    ProvedorIndisponivelError,
)
from apps.provedores.fabrica import obter_provedor_identidade


def _buscar_conta_ativa(
    provedor: ProvedorIdentidade, login: str, *, candidato_externo: bool
) -> UsuarioIdentidadeCompatibilidade:
    """Busca a conta e aplica os motivos de falha do fluxo legado."""
    conta = provedor.buscar_usuario_compatibilidade(login)
    if conta is None:
        raise AutenticacaoError(
            "usuario_nao_encontrado"
            if candidato_externo
            else "credenciais_invalidas"
        )
    if not conta.ativo:
        raise AutenticacaoError("usuario_nao_encontrado")
    return conta


def autenticar(login: str) -> DadosAutenticacao:
    """Consulta a conta, sincroniza o nome e verifica o vínculo externo.

    Args:
        login: Login validado e normalizado pela entrada da API.

    Returns:
        Dados da conta apta a seguir no fluxo de autenticação.

    Raises:
        AutenticacaoError: Se a conta for inelegível ou a integração falhar.
    """
    try:
        candidato_externo = eh_candidato_externo(login)
        provedor = obter_provedor_identidade()
        conta = _buscar_conta_ativa(
            provedor, login, candidato_externo=candidato_externo
        )
        return consultar_dados_conta(
            provedor,
            conta,
            login,
            candidato_externo=candidato_externo,
            troca_obrigatoria=conta.precisa_atualizar_senha,
        )
    except clientes.TempoLimiteConsultaError as erro:
        raise AutenticacaoError("timeout") from erro
    except (
        AlteracaoNomeRejeitadaError,
        ProvedorIndisponivelError,
        clientes.ConsultaServicoError,
    ) as erro:
        raise AutenticacaoError("integracao") from erro
