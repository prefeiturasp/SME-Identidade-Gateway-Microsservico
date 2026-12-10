"""Views dos endpoints legados de autenticação."""

import logging

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
)
from rest_framework import serializers, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.autenticacao.api_key import AutenticacaoApiKey
from apps.eol_autenticacao.api.serializers import (
    AutenticacaoExternaRequestSerializer,
    AutenticarRequestSerializer,
    AutenticarResponseSerializer,
    AutenticarSemSenhaResponseSerializer,
    RetornoUsuarioExternoSerializer,
    TextoSemValorInicial,
    ValidarContaRequestSerializer,
    ValidarContaResponseSerializer,
    ValidarLoginRequestSerializer,
)
from apps.eol_autenticacao.services import autenticacao, autenticacao_sem_senha
from apps.eol_autenticacao.services.autenticacao import AutenticacaoError
from apps.eol_autenticacao.services.autenticao_externa import (
    CodigoSistemaInvalidoError,
    CredenciaisExternasInvalidasError,
    ServicoAutenticacaoExterna,
    UsuarioExternoNaoEncontradoError,
)
from apps.eol_autenticacao.services.consulta_usuario import validar_conta
from apps.eol_autenticacao.services.recuperacao_senha import (
    RecuperacaoSenhaError,
    alterar,
    normalizar_uuid,
    solicitar,
    validar,
)
from apps.provedores.excecoes import ProvedorIndisponivelError

logger = logging.getLogger(__name__)

_ERRO_GERAL = (
    "Houve um comportamento inesperado do sistema. "
    "Por favor, contate a SME."
)
_RECUSAS_AUTENTICACAO = {
    "credenciais_invalidas": (
        status.HTTP_401_UNAUTHORIZED,
        "Usuário ou senha incorretos.",
    ),
    "usuario_nao_encontrado": (
        status.HTTP_401_UNAUTHORIZED,
        "Usuário não encontrado.",
    ),
    "funcoes_externas_nao_vinculadas": (
        status.HTTP_400_BAD_REQUEST,
        "Nenhuma função externa foi vinculada.",
    ),
}
_ERROS_AUTENTICACAO = {
    **_RECUSAS_AUTENTICACAO,
    "integracao": (status.HTTP_502_BAD_GATEWAY, _ERRO_GERAL),
    "timeout": (status.HTTP_504_GATEWAY_TIMEOUT, _ERRO_GERAL),
}


class ValidarContaView(APIView):
    """Confirma a identidade da conta para os serviços internos."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["EOL Autenticação"],
        summary="Confirmar conta ativa no provedor de identidade",
        request=ValidarContaRequestSerializer,
        responses={
            200: ValidarContaResponseSerializer,
            400: OpenApiResponse(description="Dados da conta inválidos."),
            401: OpenApiResponse(description="API key ausente ou inválida."),
            503: OpenApiResponse(description="Provedor indisponível."),
        },
    )
    def post(self, request: Request) -> Response:
        """Consulta o provedor sem acionar a emissão de tokens.

        Args:
            request: Requisição com o identificador da conta e o login.

        Returns:
            HTTP 200 com o campo booleano ``valida``, ou HTTP 503 quando
            o provedor de identidade está indisponível.

        Raises:
            ValidationError: Se os campos da requisição forem inválidos.
        """
        entrada = ValidarContaRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            valida = validar_conta(**entrada.validated_data)
        except ProvedorIndisponivelError:
            return Response(status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"valida": valida})


class AlterarSenhaSerializer(serializers.Serializer):
    """Campos de formulário e mensagens exigidos pelo contrato legado."""

    Token = TextoSemValorInicial(
        help_text="Código de recuperação recebido no link enviado por e-mail.",
        trim_whitespace=False,
        error_messages={
            "required": (
                "É necessario informar o token de recuperação de senha"
            ),
            "blank": "É necessario informar o token de recuperação de senha",
        },
    )
    Senha = TextoSemValorInicial(
        help_text="Nova senha, com 8 a 12 caracteres, sem espaços.",
        trim_whitespace=False,
        write_only=True,
        error_messages={
            "required": "É necessario informar a nova senha",
            "blank": "É necessario informar a nova senha",
        },
    )


class JSONLegadoParser(JSONParser):
    """Aceita o media type usado pelo cliente .NET do Novo SGP."""

    media_type = "application/json-patch+json"


class RecuperacaoBaseView(APIView):
    """Converte erros de negócio em strings JSON como a API legada."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, JSONLegadoParser]

    def handle_exception(self, exc: Exception) -> Response:
        """Adapta os erros da integração para o contrato público.

        Args:
            exc: Exceção levantada durante o processamento da requisição.

        Returns:
            Resposta com o status e a mensagem do adaptador do MS-Token,
            ou a resposta produzida pelo tratamento padrão do DRF.
        """
        if isinstance(exc, RecuperacaoSenhaError):
            return Response(str(exc), status=exc.status)
        return super().handle_exception(exc)


class RecuperarSenhaView(RecuperacaoBaseView):
    """Solicita recuperação pelo login (string JSON) e código do sistema."""

    @extend_schema(
        summary="Solicitar recuperação de senha",
        description=(
            "Envia ao e-mail cadastrado um link para redefinir a senha. O "
            "link vale por 6 horas e substitui a solicitação anterior. "
            "Retorna o e-mail de destino."
        ),
        request={"application/json": {"type": "string", "example": ""}},
        parameters=[
            OpenApiParameter(
                "sistema",
                int,
                required=True,
                description=(
                    "Código do sistema para o qual deseja recuperar a senha."
                ),
            )
        ],
        responses={200: {"type": "string"}},
        tags=["EOL Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Solicita a recuperação e retorna o e-mail informado pelo MS-Token.

        Args:
            request: Requisição com o login como string JSON e o código
                do sistema na query string.

        Returns:
            E-mail de destino como string JSON, ou erro 400 quando o
            formato do login ou do código do sistema for inválido.
        """
        if not isinstance(request.data, str) or not request.data.strip():
            return Response("É necessario informar o login", status=400)
        try:
            sistema = int(request.query_params.get("sistema", 0))
        except (TypeError, ValueError):
            return Response("O sistema informado é inválido", status=400)
        return Response(solicitar(request.data, sistema))


class ValidarTokenView(RecuperacaoBaseView):
    """Consulta o UUID sem consumi-lo, retornando um booleano JSON."""

    @extend_schema(
        summary="Verificar código de recuperação de senha",
        description=(
            "Informa se o código de recuperação ainda pode ser usado. Retorna "
            "`false` para código inexistente, expirado ou já utilizado. A "
            "consulta não consome o código."
        ),
        request={
            "application/json": {
                "type": "string",
                "format": "uuid",
                "example": "",
            }
        },
        responses={200: {"type": "boolean"}},
        tags=["EOL Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Verifica o formato do UUID e consulta sua validade no MS-Token.

        Args:
            request: Requisição com o UUID como string JSON.

        Returns:
            Booleano JSON informado pelo MS-Token, ou erro 400 quando o
            corpo não contiver um UUID em formato válido.
        """
        if not isinstance(request.data, str) or not normalizar_uuid(
            request.data
        ):
            return Response("O token informado é inválido", status=400)
        return Response(validar(request.data))


class AlterarSenhaView(RecuperacaoBaseView):
    """Altera a senha apenas com token válido recebido via formulário."""

    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        summary="Definir nova senha com código de recuperação",
        description=(
            "Define a nova senha e invalida o código de recuperação após a "
            "troca. A senha deve ter de 8 a 12 caracteres, sem espaços, com "
            "letras maiúsculas, minúsculas e um número ou caractere especial. "
            "Senhas padrão e as últimas cinco senhas não são aceitas. Retorna "
            "o login do usuário."
        ),
        request=AlterarSenhaSerializer,
        responses={200: {"type": "string"}, 401: {"type": "string"}},
        tags=["EOL Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Encaminha o formulário legado para a troca de senha no MS-Token.

        Os nomes dos campos são lidos sem diferenciar maiúsculas de
        minúsculas, preservando o binding do contrato ASP.NET.

        Args:
            request: Requisição de formulário com os campos Token e Senha.

        Returns:
            Login como string JSON após a troca, ou erro 400 quando o
            corpo não tiver formato de formulário.

        Raises:
            rest_framework.exceptions.ValidationError: Se Token ou Senha
                estiverem ausentes ou vazios.
        """
        if not isinstance(request.data, dict):
            return Response("Formato de solicitação inválido.", status=400)
        dados = {chave.lower(): request.data[chave] for chave in request.data}
        entrada = AlterarSenhaSerializer(
            data={
                chave: dados[chave.lower()]
                for chave in ("Token", "Senha")
                if chave.lower() in dados
            }
        )
        entrada.is_valid(raise_exception=True)
        login = alterar(
            entrada.validated_data["Token"],
            entrada.validated_data["Senha"],
        )
        return Response(login)


class AutenticacaoExternaView(APIView):
    """Autentica usuários externos e devolve o contrato da API legada."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Autentica usuário externo no Keycloak",
        request=AutenticacaoExternaRequestSerializer,
        responses={
            200: RetornoUsuarioExternoSerializer,
            400: OpenApiResponse(response=OpenApiTypes.STR),
            401: OpenApiResponse(response=OpenApiTypes.STR),
            601: OpenApiResponse(response=OpenApiTypes.STR),
        },
        tags=["EOL Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Autentica o usuário e devolve os dez campos do DTO legado.

        Args:
            request: Requisição com usuário, senha e código do sistema.

        Returns:
            Resposta com os dados do usuário em caso de sucesso, ou
            mensagem de erro no formato esperado pelo Legado.

        Raises:
            ValidationError: Se os dados de entrada forem inválidos.
        """
        entrada = AutenticacaoExternaRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)

        try:
            dados = ServicoAutenticacaoExterna().autenticar(
                usuario=entrada.validated_data["usuario"],
                senha=entrada.validated_data["senha"],
                codigo_sistema=entrada.validated_data["codigoSistema"],
            )
        except CodigoSistemaInvalidoError as exc:
            resposta = Response(str(exc), status=400)
            resposta.status_code = 601
            return resposta
        except (
            UsuarioExternoNaoEncontradoError,
            CredenciaisExternasInvalidasError,
        ) as exc:
            return Response(str(exc), status=401)
        except Exception:
            logger.exception("Falha na autenticação externa do EOL.")
            return Response(_ERRO_GERAL, status=400)

        serializer = RetornoUsuarioExternoSerializer(dados)
        return Response(serializer.data, status=200)


class AutenticacaoSemSenhaView(APIView):
    """Disponibiliza os dados da conta elegível à autenticação sem senha."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Consultar dados para autenticação sem senha",
        description=(
            "Retorna os dados da conta elegível e atualiza seu nome cadastral "
            "quando o EOL tem um nome diferente."
        ),
        parameters=[
            OpenApiParameter(
                name="login",
                type={"type": "string", "maxLength": 20},
                location=OpenApiParameter.PATH,
                description="Login cadastrado no Keycloak (RF ou CPF).",
            ),
        ],
        responses={
            200: AutenticarSemSenhaResponseSerializer,
            400: OpenApiResponse(
                OpenApiTypes.OBJECT, description="Login inválido."
            ),
            401: OpenApiResponse(
                {
                    "oneOf": [
                        {"type": "string"},
                        {
                            "type": "object",
                            "properties": {"detail": {"type": "string"}},
                            "required": ["detail"],
                        },
                    ]
                },
                description=(
                    "API Key ausente ou inválida (detail). "
                    "Conta ausente, desabilitada ou sem vínculo elegível "
                    "(mensagem legada em string JSON)."
                ),
            ),
            502: OpenApiResponse(
                OpenApiTypes.STR,
                description="Falha de integração ou id_coresso inválido.",
            ),
            504: OpenApiResponse(
                OpenApiTypes.STR,
                description="Tempo de espera do microsserviço excedido.",
            ),
        },
        tags=["EOL Autenticação"],
    )
    def get(self, request: Request, login: str) -> Response:
        """Valida o login da rota e retorna o resultado da consulta."""
        entrada = ValidarLoginRequestSerializer(data={"login": login})
        entrada.is_valid(raise_exception=True)
        try:
            dados = autenticacao_sem_senha.autenticar(
                entrada.validated_data["login"]
            )
        except AutenticacaoError as erro:
            status_http, mensagem = _ERROS_AUTENTICACAO[erro.motivo]
            return Response(mensagem, status=status_http)
        return Response(AutenticarSemSenhaResponseSerializer(dados).data)


class AutenticacaoView(APIView):
    """Valida credenciais e consulta ou provisiona a conta EOL."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, JSONLegadoParser]

    @extend_schema(
        summary="Autenticar usuário EOL",
        description=(
            "Valida a senha, retorna os dados da conta elegível e atualiza "
            "seu nome cadastral. No primeiro acesso, cadastra servidores "
            "confirmados no EOL mediante validação da senha inicial."
        ),
        request=AutenticarRequestSerializer,
        responses={
            200: AutenticarResponseSerializer,
            400: OpenApiResponse(
                {"oneOf": [{"type": "object"}, {"type": "string"}]},
                description=(
                    "Entrada inválida (objeto de validação ou detail) ou "
                    "falha técnica, inclusive timeout (mensagem genérica "
                    "do legado)."
                ),
            ),
            401: OpenApiResponse(
                {
                    "oneOf": [
                        {"type": "string"},
                        {
                            "type": "object",
                            "properties": {"detail": {"type": "string"}},
                            "required": ["detail"],
                        },
                    ]
                },
                description=(
                    "API Key ausente ou inválida (detail). "
                    "Credenciais rejeitadas ou conta externa inelegível "
                    "(mensagem legada em string JSON)."
                ),
            ),
        },
        tags=["EOL Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Valida o corpo da requisição e apresenta o resultado para o SGP.

        Args:
            request: Requisição com as credenciais da conta.

        Returns:
            Dados de autenticação ou a resposta de erro do contrato legado.
        """
        entrada = AutenticarRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            dados = autenticacao.autenticar(
                entrada.validated_data["login"],
                entrada.validated_data["senha"],
            )
            return Response(AutenticarResponseSerializer(dados).data)
        except AutenticacaoError as erro:
            if recusa := _RECUSAS_AUTENTICACAO.get(erro.motivo):
                status_http, mensagem = recusa
                return Response(mensagem, status=status_http)
        except Exception as erro:
            logger.error(
                "Falha inesperada na autenticação EOL com senha (%s).",
                type(erro).__name__,
            )
        return Response(_ERRO_GERAL, status=status.HTTP_400_BAD_REQUEST)
