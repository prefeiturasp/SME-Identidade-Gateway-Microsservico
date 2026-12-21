"""Regras dos fluxos EOL de autenticação com e sem senha."""

from dataclasses import dataclass
from secrets import compare_digest
from string import Formatter
from typing import Literal
from uuid import UUID

from django.conf import settings

from apps.eol_autenticacao.services import clientes
from apps.provedores.contratos import (
    ProvedorIdentidade,
    UsuarioIdentidadeCompatibilidade,
)
from apps.provedores.excecoes import (
    AlteracaoNomeRejeitadaError,
    ContaJaExisteError,
    ProvedorIndisponivelError,
    TempoLimiteProvedorError,
)
from apps.provedores.fabrica import obter_provedor_identidade

_SISTEMA_SGP = 1000
_TAMANHO_RF = 7
_TAMANHO_SUFIXO_LOGIN = 4

MotivoFalha = Literal[
    "credenciais_invalidas",
    "usuario_nao_encontrado",
    "integracao",
    "timeout",
    "funcoes_externas_nao_vinculadas",
]


class AutenticacaoError(Exception):
    """Impede a autenticação pelo motivo informado."""

    def __init__(self, motivo: MotivoFalha) -> None:
        """Registra a causa da falha de autenticação.

        Args:
            motivo: Código que identifica a causa da falha.
        """
        self.motivo = motivo
        super().__init__(motivo)


@dataclass(frozen=True, slots=True)
class DadosAutenticacao:
    """Dados da conta e resultado da autenticação para os endpoints EOL."""

    usuario_id: UUID
    codigo_rf: str | None
    nome: str | None
    ativo: bool = True
    senha_padrao: bool = False


def eh_candidato_externo(login: str) -> bool:
    """Classifica o login segundo a regra legada de candidato externo.

    Args:
        login: Login a classificar.

    Returns:
        True se o login contiver apenas dígitos decimais e tiver mais de
        sete caracteres. Caso contrário, retorna False.

    Raises:
        Nenhuma exceção para entradas do tipo str.
    """
    return len(login) > _TAMANHO_RF and login.isdecimal()


def _obter_id_coresso(conta: UsuarioIdentidadeCompatibilidade) -> UUID:
    """Valida os identificadores e retorna o UUID de compatibilidade."""
    try:
        id_coresso = UUID((conta.id_coresso or "").strip())
    except ValueError as erro:
        raise AutenticacaoError("integracao") from erro
    if not id_coresso.int or not conta.id:
        raise AutenticacaoError("integracao")
    return id_coresso


def _senha_eh_padrao(login: str, senha: str) -> bool:
    """Compara a senha fornecida com a senha padrão gerada para o login.

    Args:
        login: Login informado na requisição.
        senha: Senha recebida, com os espaços originais.

    Returns:
        True se a senha corresponder ao padrão configurado.

    Raises:
        AutenticacaoError: Se o formato estiver ausente ou for inválido.
    """
    formato = settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO
    if not formato:
        raise AutenticacaoError("integracao")
    try:
        partes = Formatter().parse(formato)
        campos = [
            (campo, especificacao, conversao)
            for _, campo, especificacao, conversao in partes
            if campo is not None
        ]
    except ValueError as erro:
        raise AutenticacaoError("integracao") from erro
    if campos != [("sufixo_login", "", None)]:
        raise AutenticacaoError("integracao")

    sufixo = login[-_TAMANHO_SUFIXO_LOGIN:].zfill(_TAMANHO_SUFIXO_LOGIN)
    senha_esperada = formato.format(sufixo_login=sufixo)
    return compare_digest(
        senha.encode(errors="surrogatepass"),
        senha_esperada.encode(errors="surrogatepass"),
    )


def _cadastrar_primeiro_acesso(
    provedor: ProvedorIdentidade, login: str, senha: str
) -> DadosAutenticacao:
    """Provisiona a conta ou a autentica após conflito de criação."""
    if not login.isascii() or not login.isdecimal():
        raise AutenticacaoError("credenciais_invalidas")
    usuario_eol = clientes.obter_usuario_eol(login)
    if usuario_eol is None:
        raise AutenticacaoError("credenciais_invalidas")
    if not usuario_eol.rf or not usuario_eol.cpf or not usuario_eol.nome:
        raise AutenticacaoError("integracao")
    if not _senha_eh_padrao(login, senha):
        raise AutenticacaoError("credenciais_invalidas")
    try:
        conta = provedor.criar_usuario(
            login=login,
            senha=senha,
            nome=usuario_eol.nome,
            email=None,
            rf=usuario_eol.rf,
            cpf=usuario_eol.cpf,
        )
    except ContaJaExisteError as erro:
        conta_existente = provedor.buscar_usuario_compatibilidade(login)
        if conta_existente is None:
            raise AutenticacaoError("integracao") from erro
        return _autenticar_conta_existente(
            provedor,
            conta_existente,
            login,
            senha,
            candidato_externo=False,
            usuario_eol=usuario_eol,
        )
    if not conta.ativo:
        raise AutenticacaoError("integracao")
    return DadosAutenticacao(
        usuario_id=_obter_id_coresso(conta),
        codigo_rf=usuario_eol.rf,
        nome=conta.nome,
        senha_padrao=True,
    )


def consultar_dados_conta(
    provedor: ProvedorIdentidade,
    conta: UsuarioIdentidadeCompatibilidade,
    login: str,
    *,
    candidato_externo: bool,
    senha_padrao: bool = False,
    usuario_eol: clientes.DadosUsuarioEol | None = None,
) -> DadosAutenticacao:
    """Sincroniza o nome e verifica a elegibilidade da conta conhecida.

    Args:
        provedor: Adaptador usado para sincronizar o nome.
        conta: Cadastro da conta ativa no provedor.
        login: Login informado na requisição.
        candidato_externo: Indica se a conta exige verificação de vínculo.
        senha_padrao: Indica se a senha informada coincide com a padrão.
        usuario_eol: Cadastro do usuário no EOL. Se omitido, a função
            consulta o EOL pelo CPF do candidato externo ou pelo RF.

    Returns:
        Dados da conta elegível para o endpoint de autenticação.

    Raises:
        AutenticacaoError: Se o identificador do provedor estiver ausente,
            o UUID de compatibilidade for inválido ou zerado, ou o candidato
            externo sem perfil no SGP não atender às regras de elegibilidade
            (funções externas vinculadas e contrato ativo em uma delas).
        AlteracaoNomeRejeitadaError: Se o provedor rejeitar o nome.
        TempoLimiteProvedorError: Se a atualização do nome exceder o prazo.
        ProvedorIndisponivelError: Se a sincronização do nome falhar.
        clientes.TempoLimiteConsultaError: Se uma consulta exceder o prazo.
        clientes.ConsultaServicoError: Se falhar uma consulta de integração.
    """
    id_coresso = _obter_id_coresso(conta)
    codigo_rf = (conta.rf or "").strip() or login
    if usuario_eol is None:
        usuario_eol = clientes.obter_usuario_eol(
            login if candidato_externo else codigo_rf,
            por_cpf=candidato_externo,
        )
    nome_eol = usuario_eol.nome if usuario_eol else None
    if nome_eol and nome_eol != " ".join(conta.nome.split()):
        provedor.alterar_nome(conta.id, nome_eol)

    if candidato_externo and not clientes.possui_perfil_no_sistema(
        conta.id, _SISTEMA_SGP
    ):
        funcoes_externas = clientes.obter_funcoes_externas()

        if not funcoes_externas:
            raise AutenticacaoError("funcoes_externas_nao_vinculadas")

        if not clientes.possui_contrato_externo_ativo(login, funcoes_externas):
            raise AutenticacaoError("usuario_nao_encontrado")

    return DadosAutenticacao(
        usuario_id=id_coresso,
        codigo_rf=codigo_rf,
        nome=nome_eol or conta.nome,
        senha_padrao=senha_padrao,
    )


def tratar_conta_inativa(*, candidato_externo: bool) -> DadosAutenticacao:
    """Retorna o resultado legado de conta inativa ou recusa o externo.

    Args:
        candidato_externo: Indica se o login foi classificado como externo.

    Returns:
        DadosAutenticacao da conta interna com ativo=False, UUID zerado
        e campos codigo_rf e nome iguais a None.

    Raises:
        AutenticacaoError: Se o candidato for externo, com o motivo
            "usuario_nao_encontrado".
    """
    if candidato_externo:
        raise AutenticacaoError("usuario_nao_encontrado")
    return DadosAutenticacao(
        usuario_id=UUID(int=0), codigo_rf=None, nome=None, ativo=False
    )


def _autenticar_conta_existente(
    provedor: ProvedorIdentidade,
    conta: UsuarioIdentidadeCompatibilidade,
    login: str,
    senha: str,
    *,
    candidato_externo: bool,
    usuario_eol: clientes.DadosUsuarioEol | None = None,
) -> DadosAutenticacao:
    """Aplica as regras de conta existente e valida a credencial."""
    if not conta.ativo:
        return tratar_conta_inativa(candidato_externo=candidato_externo)

    resultado = provedor.validar_credenciais(conta, senha)
    if resultado == "credencial_rejeitada":
        raise AutenticacaoError("credenciais_invalidas")

    return consultar_dados_conta(
        provedor,
        conta,
        login,
        candidato_externo=candidato_externo,
        senha_padrao=_senha_eh_padrao(login, senha),
        usuario_eol=usuario_eol,
    )


def autenticar(login: str, senha: str) -> DadosAutenticacao:
    """Autentica a conta ou cadastra o servidor no primeiro acesso.

    Args:
        login: Login validado e normalizado pela entrada da API.
        senha: Senha recebida do usuário.

    Returns:
        Dados de autenticação ou a situação de uma conta interna inativa.

    Raises:
        AutenticacaoError: Se as credenciais forem inválidas, o usuário não
            for encontrado, faltarem funções externas vinculadas ou uma
            integração falhar ou exceder o prazo.
    """
    candidato_externo = eh_candidato_externo(login)
    try:
        provedor = obter_provedor_identidade()
        conta = provedor.buscar_usuario_compatibilidade(login)
        if conta is not None:
            return _autenticar_conta_existente(
                provedor,
                conta,
                login,
                senha,
                candidato_externo=candidato_externo,
            )
        if candidato_externo:
            raise AutenticacaoError("usuario_nao_encontrado")
        return _cadastrar_primeiro_acesso(provedor, login, senha)
    except (
        clientes.TempoLimiteConsultaError,
        TempoLimiteProvedorError,
    ) as erro:
        raise AutenticacaoError("timeout") from erro
    except (
        AlteracaoNomeRejeitadaError,
        ProvedorIndisponivelError,
        clientes.ConsultaServicoError,
    ) as erro:
        raise AutenticacaoError("integracao") from erro
