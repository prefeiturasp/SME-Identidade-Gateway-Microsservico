"""Consulta e composição dos dados de acesso da Sondagem."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from os import getenv
from typing import Literal
from uuid import UUID

import jwt
from django.core.exceptions import ImproperlyConfigured

from apps.eol_autenticacao_sondagem.services import clientes
from apps.provedores.contratos import UsuarioIdentidade
from apps.provedores.excecoes import (
    ProvedorIndisponivelError,
    TempoLimiteProvedorError,
)
from apps.provedores.fabrica import (
    obter_provedor_autorizacao,
    obter_provedor_identidade,
)

_DURACAO_TOKEN_MINUTOS = 180

#Claim de login da microsoft
_CLAIM_NOME_IDENTIDADE = (
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"  # NOSONAR
)


@dataclass(frozen=True, slots=True)
class DadosAcessoSondagem:
    """Token assinado e dados de acesso projetados das claims."""

    token: str
    data_expiracao_token: datetime
    permissoes: list[int]


class AutorizacaoError(Exception):
    """Impede a autorização pelo motivo informado."""

    def __init__(
        self,
        motivo: Literal["usuario_nao_encontrado", "integracao", "timeout"],
    ) -> None:
        self.motivo = motivo
        super().__init__(motivo)


def _construir_token_sondagem(
    login: str,
    conta: UsuarioIdentidade | None,
    perfil: UUID,
    permissoes: list[int],
    nbf: datetime,
    duracao_minutos: int = _DURACAO_TOKEN_MINUTOS,
) -> str:
    """Assina o JWT da Sondagem com as claims do legado."""
    if conta is None:
        raise AutorizacaoError("usuario_nao_encontrado")

    emissor = getenv("EOL_JWT_ISSUER")
    audiencia = getenv("EOL_JWT_AUDIENCE")
    chave = getenv("EOL_JWT_SIGNING_KEY")
    if not emissor or not audiencia or not chave:
        raise ImproperlyConfigured(
            "Configure EOL_JWT_ISSUER, EOL_JWT_AUDIENCE e EOL_JWT_SIGNING_KEY."
        )

    claims: dict[str, str | datetime | list[str]] = {
        _CLAIM_NOME_IDENTIDADE: login,
        "login": login,
        "nome": conta.nome,
        "rf": conta.rf or "",
        "perfil": str(perfil),
        "iss": emissor,
        "aud": audiencia,
        "nbf": nbf,
        "exp": nbf + timedelta(minutes=duracao_minutos),
    }

    codigos = (
        permissoes
    )
    roles = [str(codigo) for codigo in codigos]
    if roles:
        claims["roles"] = roles[0] if len(roles) == 1 else roles

    return jwt.encode(claims, chave, algorithm="HS256")


def autorizar_usuario_sondagem(
    login: str, perfil: UUID
) -> DadosAcessoSondagem:
    """Consulta a conta ativa e emite os dados de acesso ao perfil.

    Args:
        login: Login cadastrado no Keycloak.
        perfil: Identificador do perfil consultado.

    Returns:
        Token assinado, data de expiração e códigos legados de permissão.

    Raises:
        AutorizacaoError: Se a conta for inelegível ou a integração falhar.
    """
    try:
        provedor_identidade = obter_provedor_identidade()
        conta = provedor_identidade.buscar_usuario_compatibilidade(login)
        if conta is None or not conta.ativo:
            raise AutorizacaoError("usuario_nao_encontrado")

        provedor_autorizacao = obter_provedor_autorizacao()
        acessos = provedor_autorizacao.consultar(perfil)
        print(acessos)
        permissoes = clientes.busca_permissoes_sondagem_no_sistema(acessos)

        agora = datetime.now(UTC).replace(microsecond=0)
        token = _construir_token_sondagem(
            login, conta, perfil, permissoes, nbf=agora
        )
        expiracao = agora + timedelta(minutes=_DURACAO_TOKEN_MINUTOS)
        return DadosAcessoSondagem(
            token=token,
            data_expiracao_token=expiracao,
            permissoes=permissoes,
        )
    except (
        clientes.TempoLimiteConsultaError,
        TempoLimiteProvedorError,
    ) as erro:
        raise AutorizacaoError("timeout") from erro
    except (
        clientes.ConsultaServicoError,
        ProvedorIndisponivelError,
        ImproperlyConfigured,
        jwt.PyJWTError,
    ) as erro:
        raise AutorizacaoError("integracao") from erro
