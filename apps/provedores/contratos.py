"""Contrato de identidade independente da implementação do provedor."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypedDict
from uuid import UUID


@dataclass(frozen=True, slots=True)
class UsuarioIdentidade:
    """Dados da conta usados pelas regras de recuperação.

    Attributes:
        id: Identificador da conta no contexto do provedor.
        login: Login cadastrado da conta.
        nome: Nome completo para apresentação ao usuário.
        email: Endereço cadastrado, quando disponível.
        ativo: Indica se a conta está habilitada.
        rf: Registro funcional, quando disponível.
        cpf: CPF, quando disponível.
    """

    id: str
    login: str
    nome: str
    email: str | None
    ativo: bool
    rf: str | None = None
    cpf: str | None = None


class RecursoAutorizacao(TypedDict):
    """Identificador e atributos de um recurso no provedor de autorização."""

    id: str
    atributos: dict[str, list[str]]


class AcessoAutorizacao(TypedDict):
    """Ações concedidas sobre um recurso, sem equivalências legadas."""

    recurso: RecursoAutorizacao
    acoes: list[str]


class ProvedorAutorizacao(Protocol):
    """Consulta de concessões por perfil independente do fornecedor."""

    def consultar(
        self, perfil: UUID, sistema: int = 1000
    ) -> list[AcessoAutorizacao]:
        """Retorna recursos e nomes das ações concedidas ao perfil."""
        ...

    def atribuir_perfil(
        self,
        usuario_id: str,
        perfil: UUID,
        sistema: int = 1000,
    ) -> None:
        """Atribue um perfil à conta quando ainda não estiver associado.

        Args:
            usuario_id: Identificador interno da conta no provedor.
            perfil: GUID original do perfil no CoreSSO.
            sistema: Código do sistema ao qual pertence o perfil.

        Raises:
            ProvedorIndisponivelError: Se a atribuição não for concluída.
        """
        ...

    def remover_perfil(
        self,
        usuario_id: str,
        perfil: UUID,
        sistema: int = 1000,
    ) -> None:
        """Remove um perfil da conta quando estiver associado.

        Args:
            usuario_id: Identificador interno da conta no provedor.
            perfil: GUID original do perfil no CoreSSO.
            sistema: Código do sistema de origem.

        Raises:
            ProvedorIndisponivelError: Se a remoção não for concluída.
        """
        ...


@dataclass(frozen=True, slots=True)
class UsuarioIdentidadeCompatibilidade(UsuarioIdentidade):
    """Dados da conta usados na autenticação compatível com o EOL.

    Attributes:
        id_coresso: Identificador da conta no CoreSSO, quando disponível.
        precisa_atualizar_senha: Indica troca de senha obrigatória.
        acoes_obrigatorias: Ações pendentes no momento da consulta ao provedor.
    """

    id_coresso: str | None = None
    precisa_atualizar_senha: bool = False
    acoes_obrigatorias: tuple[str, ...] = ()


ResultadoValidacaoCredenciais = Literal[
    "credencial_valida", "credencial_rejeitada", "troca_obrigatoria"
]


class ProvedorIdentidade(Protocol):
    """Operações de autenticação, cadastro e gestão de credenciais."""

    @property
    def contexto(self) -> str:
        """Retorna o contexto que separa as contas do provedor.

        Returns:
            Identificador estável do contexto de identidade.
        """
        ...

    def buscar_usuario_por_login(self, login: str) -> UsuarioIdentidade | None:
        """Busca uma conta pelo login exato.

        Args:
            login: Login cadastrado, sem busca alternativa por atributos.

        Returns:
            Conta normalizada ou None quando não encontrada.
        """
        ...

    def obter_id_por_login(self, login: str) -> str | None:
        """Resolve RF, CPF, e-mail ou username para o ID da conta.

        Returns:
            ID da conta ou None quando o login não existir.

        Raises:
            ConsultaUsuariosIndisponivelError: Se a consulta falhar.
        """
        ...

    def buscar_usuario_compatibilidade(
        self, login: str
    ) -> UsuarioIdentidadeCompatibilidade | None:
        """Busca pelo login exato e inclui o identificador do CoreSSO.

        Returns:
            Conta normalizada ou None quando o login não existir.

        Raises:
            ProvedorIndisponivelError: Se a consulta falhar.
        """
        ...

    def listar_ids_por_email(self, email: str) -> Iterable[str]:
        """Retorna os IDs de todas as contas com o e-mail exato.

        Raises:
            ConsultaUsuariosIndisponivelError: Se a consulta falhar.
        """
        ...

    def consultar_dados_usuario(self, login: str) -> dict[str, Any] | None:
        """Consulta os dados cadastrais por RF, CPF, e-mail ou username.

        Returns:
            Dados da conta ou None quando o login não existir.

        Raises:
            ConsultaUsuariosIndisponivelError: Se a consulta falhar.
        """
        ...

    def obter_usuario(self, usuario_id: str) -> UsuarioIdentidade:
        """Consulta uma conta pelo identificador persistido.

        Args:
            usuario_id: Identificador da conta no contexto atual.

        Returns:
            Conta normalizada pelo adaptador.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
        """
        ...

    def preparar_alteracao_senha(
        self, usuario_id: str, historico_minimo: int
    ) -> None:
        """Verifica a política e prepara uma senha definitiva.

        Args:
            usuario_id: Identificador da conta.
            historico_minimo: Quantidade mínima de senhas no histórico.

        Raises:
            PoliticaSenhaIncompativelError: Se o histórico não for atendido.
        """
        ...

    def alterar_senha(self, usuario_id: str, senha: str) -> None:
        """Define uma senha definitiva para a conta.

        Args:
            usuario_id: Identificador da conta.
            senha: Nova credencial, já validada pelas regras da aplicação.

        Raises:
            AlteracaoSenhaRejeitadaError: Se o provedor confirmar rejeição.
            ProvedorIndisponivelError: Se o resultado não puder ser confirmado.
        """
        ...

    def alterar_nome(self, usuario_id: str, nome: str) -> None:
        """Defina o nome completo da conta.

        Args:
            usuario_id: Identificador da conta.
            nome: Novo nome completo.

        Raises:
            AlteracaoNomeRejeitadaError: Se o nome for vazio ou rejeitado.
            ProvedorIndisponivelError: Se o resultado não puder ser confirmado.
        """
        ...

    def alterar_email(
        self,
        conta: UsuarioIdentidade,
        email: str,
    ) -> None:
        """Atualiza o e-mail da conta.

        Args:
            conta: Conta identificada no provedor.
            email: Novo endereço de e-mail.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
            ProvedorIndisponivelError: Se a alteração não puder ser concluída.
        """
        ...

    def criar_usuario(
        self,
        *,
        login: str,
        senha: str | None,
        nome: str,
        email: str | None,
        rf: str | None,
        cpf: str,
        com_senha_temporaria: bool = False,
    ) -> UsuarioIdentidadeCompatibilidade:
        """Provisiona uma conta a partir do cadastro do EOL.

        Args:
            login: Login desejado para a conta.
            senha: Senha inicial. Use None para criar a conta sem senha.
            nome: Nome completo do usuário.
            email: Endereço cadastrado, quando disponível.
            rf: Registro funcional confirmado no EOL, ou None para uma
                conta externa sem RF.
            cpf: CPF confirmado no EOL.
            com_senha_temporaria: Indica se a senha fornecida é temporária.

        Returns:
            Conta criada com identificador de compatibilidade persistido.

        Raises:
            ContaJaExisteError: Se o provedor confirmar conflito de cadastro.
            TempoLimiteProvedorError: Se a operação exceder o tempo limite.
            ProvedorIndisponivelError: Se a criação falhar ou for incerta.
        """
        ...

    def validar_credenciais(
        self, conta: UsuarioIdentidadeCompatibilidade, senha: str
    ) -> ResultadoValidacaoCredenciais:
        """Verifica a senha da conta conhecida pelo provedor.

        Args:
            conta: Conta localizada previamente pelo login exato.
            senha: Credencial recebida do usuário.

        Returns:
            Resultado da validação. A troca obrigatória exige comprovação da
            senha e de que essa é a única ação obrigatória pendente.

        Raises:
            TempoLimiteProvedorError: Se a operação exceder o tempo limite.
            ProvedorIndisponivelError: Se a validação falhar tecnicamente.
        """
        ...

    def reiniciar_senha(
        self,
        conta: UsuarioIdentidade,
        senha: str,
        temporaria: bool = True,
    ) -> None:
        """Reinicia a senha da conta no Keycloak.

        Args:
            conta: Conta identificada no realm.
            senha: Senha padrão.
            temporaria: Indica se a senha deve ser temporária.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
            ProvedorIndisponivelError: Se a alteração não puder ser concluída.
        """
        ...

    def limpar_historico_senhas_por_usuario(
        self,
        conta_id: str,
    ) -> int:
        """Limpa o histórico de senhas do usuário no Keycloak.

        Args:
            conta_id: Identificador da conta no contexto do provedor.

        Returns:
            Quantidade de registros removidos do histórico.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
            ProvedorIndisponivelError: Se a operação falhar tecnicamente.
        """
        ...

    def ativar_usuario(self, conta_id: str) -> None:
        """Ativa a conta no Keycloak.

        Args:
            conta_id: Identificador da conta no contexto do provedor.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
            ProvedorIndisponivelError: Se a alteração não puder ser concluída.
        """
        ...

    def obter_id_por_coresso(self, usuario_id: UUID) -> str | None:
        """Consulta o identificador da conta pelo UUID do CoreSSO.

        Args:
            usuario_id: Identificador original do usuário no CoreSSO.

        Returns:
            Identificador interno da conta no provedor ou None quando ausente.

        Raises:
            ProvedorIndisponivelError: Se a consulta falhar ou for ambígua.
        """
        ...
