"""Views do fluxo de login e níveis de acesso."""

import logging

import httpx
from django.conf import settings
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    OpenApiTypes,
    extend_schema,
)
from keycloak.exceptions import KeycloakError
from requests.exceptions import Timeout
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.autenticacao import keycloak_admin
from apps.autenticacao.api.serializers import (
    ClientTokenRequestSerializer,
    ClientTokenResponseSerializer,
    DadosAcessoResponseSerializer,
    DadosUsuarioResponseSerializer,
    LoginRequestSerializer,
    LoginResponseSerializer,
    LogoutNotificacaoRequestSerializer,
    LogoutRequestSerializer,
    LogoutResponseSerializer,
    OperacaoConfirmadaResponseSerializer,
    PerfisPorLoginResponseSerializer,
    SistemasPorLoginResponseSerializer,
    ValidarClientTokenRequestSerializer,
    ValidarClientTokenResponseSerializer,
    ValidarTokenRequestSerializer,
    ValidarTokenResponseSerializer,
)
from apps.autenticacao.api_key import AutenticacaoApiKey
from apps.autenticacao.gatilho_auditoria import disparar_gatilho
from apps.autenticacao.keycloak_admin import (
    ERRO_USUARIO_NAO_ENCONTRADO,
    EmissaoTokenError,
)
from apps.core.api_clients import get_api_client
from apps.core.diagnostico import cadeia_excecoes, registrar_falha
from apps.core.http import resposta_do_servico

logger = logging.getLogger(__name__)

_TOKEN_MS_INDISPONIVEL = {"erro": "token-ms indisponível"}
_TOKEN_MS_TIMEOUT = {"erro": "token-ms timeout"}

_client = get_api_client("token")


def _falha_login(erro: Exception) -> Response:
    """Separa timeout de falha de integração sem expor o erro do provedor.

    Args:
        erro: Falha da consulta de usuário ou da emissão do token.

    Returns:
        Resposta HTTP com mensagem segura para o consumidor.
    """
    timeout = any(
        isinstance(causa, (Timeout, TimeoutError))
        or (isinstance(causa, KeycloakError) and causa.response_code == 504)
        for causa in cadeia_excecoes(erro)
    )
    registrar_falha(
        "login", erro, motivo="timeout" if timeout else "integracao"
    )
    if timeout:
        return Response(
            {"detalhe": "Tempo limite do provedor de identidade excedido."},
            status=504,
        )
    return Response(
        {"detalhe": "Provedor de identidade indisponível."}, status=502
    )


class LoginView(APIView):
    """Autentica um usuário no Keycloak e retorna os tokens OIDC."""

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        request=LoginRequestSerializer,
        examples=[
            OpenApiExample(
                "Credenciais do usuário",
                value={"login": "", "senha": ""},
                request_only=True,
            )
        ],
        responses={
            200: LoginResponseSerializer,
            204: OpenApiResponse(description="Usuário não encontrado."),
            400: OpenApiResponse(
                OpenApiTypes.OBJECT, description="Entrada inválida."
            ),
            401: OpenApiResponse(
                OpenApiTypes.OBJECT,
                description="Credenciais ou API Key inválidas.",
            ),
            502: OpenApiResponse(
                OpenApiTypes.OBJECT,
                description="Falha no provedor de identidade.",
            ),
            504: OpenApiResponse(
                OpenApiTypes.OBJECT,
                description="Tempo limite do provedor excedido.",
            ),
        },
        tags=["Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Recebe login/senha e autentica contra o Keycloak.

        Após autenticar, dispara o gatilho de auditoria sem deixar que
        uma falha no aviso impeça o login.

        Args:
            request: Requisição HTTP com ``login`` e ``senha``.

        Returns:
            Identidade autenticada e tokens OIDC do Keycloak;
            ``401`` se a senha for inválida; ``204`` (sem corpo) se o
            login não existir no Keycloak. Falhas do provedor retornam
            ``504`` por tempo limite ou ``502`` nas demais falhas técnicas.

        Raises:
            ValidationError: Se as credenciais não forem preenchidas.
        """
        entrada = LoginRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)

        try:
            resultado = keycloak_admin.autenticar(
                entrada.validated_data["login"],
                entrada.validated_data["senha"],
            )
        except (KeycloakError, EmissaoTokenError, OSError) as erro:
            return _falha_login(erro)
        if not resultado["autenticado"]:
            if resultado.get("erro") == ERRO_USUARIO_NAO_ENCONTRADO:
                return Response(status=204)
            return Response(
                {"detalhe": "Usuário ou senha incorretos."}, status=401
            )

        if not all(
            isinstance(resultado.get(campo), str) and resultado[campo].strip()
            for campo in ("access_token", "refresh_token")
        ):
            return _falha_login(EmissaoTokenError())

        disparar_gatilho(
            settings.KEYCLOAK_REALM,
            resultado.get("kc_user_id"),
        )

        saida = LoginResponseSerializer(resultado)
        return Response(saida.data)


class LogoutView(APIView):
    """Encerra a sessão de um usuário no Keycloak.

    O Gateway não mantém sessão própria — encerrar a sessão depende
    de repassar ao Keycloak o ``refresh_token`` obtido no login.
    """

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        request=LogoutRequestSerializer,
        responses=LogoutResponseSerializer,
        tags=["Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Recebe o refresh token e encerra a sessão no Keycloak.

        Dispara também o gatilho de auditoria, no mesmo padrão do
        login — acessório e silencioso em caso de falha.

        Args:
            request: Requisição HTTP com ``refresh_token``.

        Returns:
            Confirmação do encerramento; ``400`` se o
            ``refresh_token`` não vier no corpo.
        """
        entrada = LogoutRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)

        resultado = keycloak_admin.encerrar_sessao(
            entrada.validated_data["refresh_token"]
        )

        disparar_gatilho(
            settings.KEYCLOAK_REALM,
            resultado.get("kc_user_id"),
        )

        saida = LogoutResponseSerializer({"situacao": "sessao_encerrada"})
        return Response(saida.data)


class DadosUsuarioView(APIView):
    """Retorna dados cadastrais de um usuário, direto no Keycloak.

    Equivale a ``GET /api/AutenticacaoSgp/{login}/dados``.
    """

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        responses=DadosUsuarioResponseSerializer,
        tags=["Autenticação"],
    )
    def get(self, request: Request, login: str) -> Response:
        """Retorna os dados cadastrais de um usuário.

        Args:
            request: Requisição HTTP recebida.
            login: RF, CPF, e-mail ou username do usuário.

        Returns:
            Dados cadastrais do usuário, ou 204 (sem corpo) se não
            encontrado.
        """
        dados = keycloak_admin.obter_dados_usuario(login)
        if not dados:
            return Response(status=204)

        saida = DadosUsuarioResponseSerializer(dados)
        return Response(saida.data)


def _resolver_conta_keycloak(login: str) -> dict | None:
    """Resolve a conta normalizada do Keycloak a partir do login.

    O SME-Identidade-Token-Microsservico indexa a projeção de
    autorização por ``usuario_id`` (UUID igual ao ``kc_user_id`` do
    Keycloak) — não por RF/CPF/e-mail como as rotas deste módulo
    recebem. Reaproveita ``obter_dados_usuario`` (mesma normalização
    usada por ``DadosUsuarioView``) em vez de lidar com o formato
    bruto do Keycloak (``attributes`` como listas) em mais de um
    lugar — o formato retornado já é o esperado pelo
    ``Token-MS``.

    Args:
        login: RF, CPF, e-mail ou username do usuário.

    Returns:
        A conta normalizada (``kc_user_id``, ``username``, ``nome``,
        ``email``, ``ativo``, ``cpf``, ``rf``), ou ``None`` se o
        login não existir no Keycloak.
    """
    return keycloak_admin.obter_dados_usuario(login)


class PerfisPorLoginView(APIView):
    """Retorna os perfis de acesso de um usuário.

    Equivale a
    ``GET /api/AutenticacaoSgp/CarregarPerfisPorLogin/{login}``.
    Resolve o ``kc_user_id`` no Keycloak e consulta a projeção real
    no SME-Identidade-Token-Microsservico.
    """

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="sistema_id",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Identificador do sistema.",
            ),
        ],
        responses=PerfisPorLoginResponseSerializer,
        tags=["Níveis de Acesso"],
    )
    def get(self, request: Request, login: str) -> Response:
        """Retorna os perfis de acesso vinculados ao login.

        O parâmetro opcional ``sistema_id`` pode ser informado via query string
        para restringir os perfis ao sistema desejado.

        Args:
            request: Requisição HTTP recebida.
            login: RF, CPF ou login do usuário.

        Returns:
            Lista de perfis de acesso do usuário; 204 (sem corpo) se
            o login não existir no Keycloak ou não houver projeção
            para ele no Token-MS.
        """
        sistema_id = request.query_params.get("sistema_id")

        conta = _resolver_conta_keycloak(login)
        if not conta:
            return Response(status=204)

        params = {}

        if sistema_id:
            params["sistema_id"] = sistema_id

        try:
            resposta = _client.get(
                f"/api/v1/perfis/{conta['kc_user_id']}/",
                params=params,
            )
        except httpx.TimeoutException:
            return Response(_TOKEN_MS_TIMEOUT, status=504)
        except httpx.TransportError:
            return Response(_TOKEN_MS_INDISPONIVEL, status=502)

        if resposta.status_code == 404:
            return Response(status=204)
        if resposta.status_code != 200:
            return resposta_do_servico(resposta)

        projecao = resposta.json()
        saida = PerfisPorLoginResponseSerializer(
            {"rf": projecao.get("rf"), "perfis": projecao.get("perfis", [])}
        )
        return Response(saida.data)


class SistemasPorLoginView(APIView):
    """Retorna os sistemas distintos aos quais um usuário tem acesso.

    Resolve o ``kc_user_id`` no Keycloak e consulta a lista de
    sistemas consolidada pelo SME-Identidade-Token-Microsservico
    (``GET /api/v1/perfis/{usuario_id}/sistemas/``).
    """

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        responses=SistemasPorLoginResponseSerializer,
        tags=["Níveis de Acesso"],
    )
    def get(self, request: Request, login: str) -> Response:
        """Retorna os sistemas distintos vinculados ao login.

        Args:
            request: Requisição HTTP recebida.
            login: RF, CPF ou login do usuário.

        Returns:
            Lista de sistemas do usuário; 204 (sem corpo) se o login
            não existir no Keycloak ou não houver projeção para ele
            no Token-MS.
        """
        conta = _resolver_conta_keycloak(login)
        if not conta:
            return Response(status=204)

        try:
            resposta = _client.get(
                f"/api/v1/perfis/{conta['kc_user_id']}/sistemas/",
            )
        except httpx.TimeoutException:
            return Response(_TOKEN_MS_TIMEOUT, status=504)
        except httpx.TransportError:
            return Response(_TOKEN_MS_INDISPONIVEL, status=502)

        if resposta.status_code == 404:
            return Response(status=204)
        if resposta.status_code != 200:
            return resposta_do_servico(resposta)

        corpo = resposta.json()
        saida = SistemasPorLoginResponseSerializer(
            {"sistemas": corpo.get("sistemas", [])}
        )
        return Response(saida.data)


class DadosAcessoView(APIView):
    """Retorna o contexto de acesso completo de um usuário/perfil.

    Equivale a ``GET /api/AutenticacaoSgp/CarregarDadosAcesso/
    usuarios/{login}/perfis/{perfil}``.

    O JWT enriquecido é gerado pelo SME-Identidade-Token-Microsserviço,
    que é responsável por buscar a projeção de autorização, compor as
    claims e assinar o token.

    O Gateway apenas solicita o token ao Token-MS e retorna o contexto
    de acesso ao cliente.
    """

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="sistema_id",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Identificador do sistema.",
            ),
        ],
        responses=DadosAcessoResponseSerializer,
        tags=["Níveis de Acesso"],
    )
    def get(
        self,
        request: Request,
        login: str,
        perfil: str,
    ) -> Response:
        """Retorna o token enriquecido e as permissões reais do perfil.

        O parâmetro opcional ``sistema_id`` pode ser informado via query string
            para restringir os perfis ao sistema desejado.

        Args:
            request: Requisição HTTP recebida.
            login: RF, CPF ou login do usuário.
            perfil: Identificador do perfil selecionado.

        Returns:
            Token enriquecido e permissões associadas ao perfil; 204
            (sem corpo) se o login não existir no Keycloak ou não
            houver projeção para ele no Token-MS.
        """
        sistema_id = request.query_params.get("sistema_id")

        conta = _resolver_conta_keycloak(login)
        if not conta:
            return Response(status=204)

        try:
            resposta = _client.post(
                f"/api/v1/token/enriquecido/{conta['kc_user_id']}/",
                payload={
                    **conta,
                    "perfil": perfil,
                    "sistema_id": sistema_id,
                },
            )
        except httpx.TimeoutException:
            return Response(_TOKEN_MS_TIMEOUT, status=504)
        except httpx.TransportError:
            return Response(_TOKEN_MS_INDISPONIVEL, status=502)

        if resposta.status_code == 404:
            return Response(status=204)
        if resposta.status_code != 200:
            return resposta_do_servico(resposta)

        dados_token = resposta.json()
        saida = DadosAcessoResponseSerializer(
            {
                "token": dados_token.get("token"),
                "data_expiracao_token": dados_token.get("data_expiracao"),
                "permissoes": dados_token.get(
                    "permissoes",
                    [],
                ),
            }
        )
        return Response(saida.data)


class ValidarTokenView(APIView):
    """Valida um token enriquecido sem exigir decodificação no cliente."""

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        request=ValidarTokenRequestSerializer,
        responses=ValidarTokenResponseSerializer,
        tags=["Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Repassa o token ao Token-MS e devolve o resultado da validação.

        Args:
            request: Requisição HTTP com ``token``.

        Returns:
            ``{"valido", "expirado", "claims"}`` — mesmo contrato do
            Token-MS, repassado sem transformação.
        """
        entrada = ValidarTokenRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)

        try:
            resposta = _client.post(
                "/api/v1/token/validar/",
                payload=entrada.validated_data,
            )
        except httpx.TimeoutException:
            return Response(_TOKEN_MS_TIMEOUT, status=504)
        except httpx.TransportError:
            return Response(_TOKEN_MS_INDISPONIVEL, status=502)

        return resposta_do_servico(resposta)


class LogoutNotificacaoView(APIView):
    """Recebe notificações de logout global do SSO-Microsservico.

    Endpoint de teste E2E do mecanismo de logout global do SSO-MS:
    quando uma sessão compartilhada é encerrada, o SSO-MS notifica em
    paralelo cada sistema conectado. O Gateway não mantém sessão
    própria (ver ``LogoutView``), então apenas confirma o recebimento
    da notificação, sem invalidar nada localmente.
    """

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        request=LogoutNotificacaoRequestSerializer,
        responses=OperacaoConfirmadaResponseSerializer,
        tags=["Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Registra o recebimento de uma notificação de logout global.

        Args:
            request: Requisição HTTP com ``sessao_id``, ``login`` e
                ``kc_user_id``.

        Returns:
            Confirmação do recebimento da notificação.
        """
        entrada = LogoutNotificacaoRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)

        logger.info(
            "Notificação de logout global recebida: login=%s sessao_id=%s",
            entrada.validated_data["login"],
            entrada.validated_data["sessao_id"],
        )

        saida = OperacaoConfirmadaResponseSerializer(
            {"situacao": "notificacao_recebida"}
        )
        return Response(saida.data)


class ClientTokenView(APIView):
    """Autentica um sistema no Keycloak via Client Credentials.

    Expõe o fluxo de autenticação machine-to-machine, independente
    da autenticação de usuários.

    O endpoint recebe ``client_id`` e ``client_secret`` e retorna
    o access token emitido pelo Keycloak para a Service Account
    associada ao client.
    """

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        request=ClientTokenRequestSerializer,
        responses=ClientTokenResponseSerializer,
        tags=["Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Obtém um access token utilizando Client Credentials.

        Args:
            request: Requisição HTTP contendo ``client_id`` e
                ``client_secret``.

        Returns:
            Resposta HTTP contendo ``access_token``, ``token_type`` e
            ``expires_in`` quando a autenticação for bem-sucedida.
            Retorna HTTP 401 quando o client não puder ser autenticado.
        """
        entrada = ClientTokenRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)

        resultado = keycloak_admin.autenticar_client(
            client_id=entrada.validated_data["client_id"],
            client_secret=entrada.validated_data["client_secret"],
        )

        if not resultado["autenticado"]:
            return Response(
                {
                    "detalhe": resultado["erro"],
                },
                status=401,
            )

        saida = ClientTokenResponseSerializer(resultado)

        return Response(saida.data)


class ValidarClientTokenView(APIView):
    """Valida um access token emitido pelo Keycloak.

    O endpoint recebe um access token e verifica sua validade por meio
    das configurações do realm do Keycloak.
    """

    authentication_classes = [AutenticacaoApiKey]

    @extend_schema(
        request=ValidarClientTokenRequestSerializer,
        responses=ValidarClientTokenResponseSerializer,
        tags=["Autenticação"],
    )
    def post(self, request: Request) -> Response:
        """Valida um access token de autenticação entre sistemas.

        Args:
            request: Requisição HTTP contendo o access token a ser
                validado.

        Returns:
            Resposta HTTP informando se o token é válido, se está
            expirado e, quando disponíveis, suas claims.
        """
        entrada = ValidarClientTokenRequestSerializer(
            data=request.data,
        )
        entrada.is_valid(raise_exception=True)

        resultado = keycloak_admin.validar_token_client(
            token=entrada.validated_data["token"],
        )

        saida = ValidarClientTokenResponseSerializer(resultado)

        return Response(saida.data)
