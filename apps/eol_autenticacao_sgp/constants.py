"""Constantes para a autenticação e autorização SGP."""

from enum import StrEnum
from typing import Literal

MENSAGEM_CAMPO_LOGIN_OBRIGATORIO_REINICIAR_SENHA_SGP = "Login obrigatório"
MENSAGEM_USUARIO_NAO_ENCONTRADO_SGP = "Usuário não encontrado"


class CodigoReiniciarSenhaSGP(StrEnum):
    """Códigos de retorno para a reinicialização de senha SGP."""

    SUCESSO = "sucesso"
    USUARIO_NAO_ENCONTRADO = "usuario_nao_encontrado"


TIPO_CODIGO_REINICIAR_SENHA_SGP = Literal[
    CodigoReiniciarSenhaSGP.SUCESSO,
    CodigoReiniciarSenhaSGP.USUARIO_NAO_ENCONTRADO,
]
