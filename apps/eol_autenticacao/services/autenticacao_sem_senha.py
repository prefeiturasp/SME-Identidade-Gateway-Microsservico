"""Regras de autenticação sem senha para contas existentes."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from apps.eol_autenticacao.services import clientes
from apps.provedores.contratos import (
    ProvedorIdentidade,
    UsuarioIdentidadeCompatibilidade,
)
from apps.provedores.excecoes import (
    AlteracaoNomeRejeitadaError,
    ProvedorIndisponivelError,
)
from apps.provedores.fabrica import obter_provedor_identidade

_SISTEMA_SGP = 1000
_TAMANHO_RF = 7

MotivoFalha = Literal[
    "credenciais_invalidas", "usuario_nao_encontrado", "integracao", "timeout"
]


class AutenticacaoSemSenhaError(Exception):
    """Impede a conclusão da autenticação sem senha pelo motivo informado."""

    def __init__(self, motivo: MotivoFalha) -> None:
        self.motivo = motivo
        super().__init__(motivo)


@dataclass(frozen=True, slots=True)
class DadosAutenticacaoSemSenha:
    """Dados do usuário no contrato de autenticação EOL."""

    usuario_id: UUID
    codigo_rf: str
    nome: str
    status: int


def _buscar_conta_ativa(
    provedor: ProvedorIdentidade, login: str, *, candidato_externo: bool
) -> UsuarioIdentidadeCompatibilidade:
    """Busca a conta e aplica os motivos de falha do fluxo legado."""
    conta = provedor.buscar_usuario_compatibilidade(login)
    if conta is None:
        raise AutenticacaoSemSenhaError(
            "usuario_nao_encontrado"
            if candidato_externo
            else "credenciais_invalidas"
        )
    if not conta.ativo:
        raise AutenticacaoSemSenhaError("usuario_nao_encontrado")
    return conta


def _obter_id_coresso(conta: UsuarioIdentidadeCompatibilidade) -> UUID:
    """Valida os identificadores da conta e retorna o UUID do CoreSSO."""
    try:
        id_coresso = UUID((conta.id_coresso or "").strip())
    except ValueError as erro:
        raise AutenticacaoSemSenhaError("integracao") from erro
    if not id_coresso.int or not conta.id:
        raise AutenticacaoSemSenhaError("integracao")
    return id_coresso


def autenticar(login: str) -> DadosAutenticacaoSemSenha:
    """Consulta a conta, sincroniza o nome e verifica o vínculo externo.

    Args:
        login: Login validado e normalizado na entrada da aplicação.

    Returns:
        Dados da conta apta a seguir no fluxo de autenticação.

    Raises:
        AutenticacaoSemSenhaError: Se a conta não for elegível ou ocorrer
            uma falha de integração.
    """
    try:
        # Para o legado, um login decimal mais longo que o RF é externo.
        candidato_externo = len(login) > _TAMANHO_RF and login.isdecimal()
        provedor = obter_provedor_identidade()
        conta = _buscar_conta_ativa(
            provedor, login, candidato_externo=candidato_externo
        )
        id_coresso = _obter_id_coresso(conta)

        # O legado usa o login como RF quando o cadastro não tem RF.
        codigo_rf = (conta.rf or "").strip() or login
        nome_eol = clientes.obter_nome_eol(
            login if candidato_externo else codigo_rf,
            candidato_externo=candidato_externo,
        )
        nome_eol = " ".join((nome_eol or "").split())
        if nome_eol and nome_eol != " ".join(conta.nome.split()):
            provedor.alterar_nome(conta.id, nome_eol)

        if (
            candidato_externo
            and not clientes.possui_perfil_no_sistema(conta.id, _SISTEMA_SGP)
            and not clientes.possui_contrato_externo_ativo(login)
        ):
            raise AutenticacaoSemSenhaError("usuario_nao_encontrado")

        return DadosAutenticacaoSemSenha(
            usuario_id=id_coresso,
            codigo_rf=codigo_rf,
            nome=nome_eol or conta.nome,
            status=5 if conta.precisa_atualizar_senha else 1,
        )
    except clientes.TempoLimiteConsultaError as erro:
        raise AutenticacaoSemSenhaError("timeout") from erro
    except (
        AlteracaoNomeRejeitadaError,
        ProvedorIndisponivelError,
        clientes.ConsultaServicoError,
    ) as erro:
        raise AutenticacaoSemSenhaError("integracao") from erro
