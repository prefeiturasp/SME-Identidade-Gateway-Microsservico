"""Consulta dos dados de acesso no contrato legado da Sondagem."""

import logging

from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    OpenApiTypes,
    extend_schema,
)
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.autenticacao.api_key import AutenticacaoApiKey
from apps.eol_autenticacao_sondagem.api.serializers import (
    AutorizacaoSondagemRequestSerializer,
    AutorizacaoSondagemResponseSerializer,
)
from apps.eol_autenticacao_sondagem.services.autorizacao import (
    AutorizacaoError,
    autorizar_usuario_sondagem,
)

_ERRO_GERAL = (
    "Houve um comportamento inesperado do sistema. Por favor, contate a SME."
)
_RECUSAS_AUTENTICACAO = {
    "usuario_nao_encontrado": (
        status.HTTP_400_BAD_REQUEST,
        "Usuário não encontrado.",
    ),
}
_RECUSAS_AUTORIZACAO = {
    **_RECUSAS_AUTENTICACAO,
    "integracao": (status.HTTP_400_BAD_REQUEST, _ERRO_GERAL),
    "timeout": (status.HTTP_400_BAD_REQUEST, _ERRO_GERAL),
}


logger = logging.getLogger(__name__)


class AutorizacaoSondagemView(APIView):
    """Consulta os dados de acesso para a conta e o perfil informados."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    renderer_classes = [JSONRenderer]

    @extend_schema(
        tags=["EOL Autenticação Sondagem"],
        summary="Consultar dados de acesso da Sondagem",
        request=None,
        parameters=[
            OpenApiParameter("login", OpenApiTypes.STR, OpenApiParameter.PATH),
            OpenApiParameter(
                "perfil", OpenApiTypes.UUID, OpenApiParameter.PATH
            ),
        ],
        responses={
            200: AutorizacaoSondagemResponseSerializer,
            (400, "application/json"): OpenApiResponse(
                response=OpenApiTypes.STR,
            )
        },
    )
    def get(self, request: Request, login: str, perfil: str) -> Response:
        """Gera pacote de autorização do Sondagem compatível com o Legado.

        Args:
            request: Requisição HTTP recebida pelo gateway.
            login: Login da conta informado na rota.
            perfil: UUID do perfil informado na rota.

        Returns:
            HTTP 200 com o token, sua expiração e os códigos de permissão,
            ou HTTP 400 com a mensagem legada em caso de falha na autorização.

        Raises:
            ValidationError: Se o login estiver em branco ou o perfil
                não for um UUID válido.
        """
        entrada = AutorizacaoSondagemRequestSerializer(
            data={
                "login": login,
                "perfil": perfil.strip()
            }
        )
        entrada.is_valid(raise_exception=True)
        try:
            dados = autorizar_usuario_sondagem(
                login, entrada.validated_data["perfil"]
            )
            return Response(AutorizacaoSondagemResponseSerializer(dados).data)
        except AutorizacaoError as erro:
            if recusa := _RECUSAS_AUTORIZACAO.get(erro.motivo):
                status_http, mensagem = recusa
                return Response(mensagem, status=status_http)
        except Exception as erro:
            logger.error(
                "Falha técnica inesperada na autorização do Sondagem (%s).",
                type(erro).__name__,
            )
        return Response(_ERRO_GERAL, status=status.HTTP_400_BAD_REQUEST)
