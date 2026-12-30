"""Serviço de alteração de senha do SGP."""

from typing import Literal

from apps.eol_autenticacao.services.autenticacao import _senha_eh_padrao
from apps.provedores.excecoes import (
    SenhaForaPoliticaError,
    SenhaNoHistoricoError,
    TempoLimiteProvedorError,
)
from apps.provedores.fabrica import obter_provedor_identidade

MotivoFalha = Literal[
    "usuario_nao_encontrado",
    "timeout",
    "integracao",
    "senha_no_historico",
    "senha_fora_politica",
    "senha_padrao",
]


class AlterarSenhaError(Exception):
    """Indica o motivo pelo qual a alteração de senha não foi concluída."""

    def __init__(self, motivo: MotivoFalha) -> None:
        """Registra o motivo da falha na alteração de senha.

        Args:
            motivo: Código que identifica a causa da falha.
        """
        self.motivo = motivo
        super().__init__(motivo)


class ServicoAlterarSenha:
    """Serviço para alteração de senhas."""

    def alterar(
        self,
        login: str,
        senha: str,
    ) -> None:
        """Define uma nova senha permanente para uma conta ativa.

        Args:
            login: Login cadastrado no provedor de identidade.
            senha: Nova senha, com os espaços originais.

        Returns:
            None após a confirmação da alteração pelo provedor.

        Raises:
            AlterarSenhaError: Se a conta estiver ausente ou inativa, se a
                senha for recusada ou se houver falha na integração.
        """
        try:
            provedor = obter_provedor_identidade()
            usuario = provedor.buscar_usuario_compatibilidade(login=login)
            if usuario is None or not usuario.ativo:
                raise AlterarSenhaError("usuario_nao_encontrado")
            if _senha_eh_padrao(login=login, senha=senha):
                raise AlterarSenhaError("senha_padrao")
            provedor.alterar_senha(usuario_id=usuario.id, senha=senha)
        except TempoLimiteProvedorError as erro:
            raise AlterarSenhaError("timeout") from erro
        except SenhaNoHistoricoError as erro:
            raise AlterarSenhaError("senha_no_historico") from erro
        except SenhaForaPoliticaError as erro:
            raise AlterarSenhaError("senha_fora_politica") from erro
        except AlterarSenhaError:
            raise
        except Exception as erro:
            raise AlterarSenhaError("integracao") from erro
