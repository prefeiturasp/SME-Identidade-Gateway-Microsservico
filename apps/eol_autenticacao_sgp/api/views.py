"""Views dos endpoints legados de autenticação do SGP."""

import logging
from collections.abc import Mapping
from typing import cast
from uuid import UUID

from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    OpenApiTypes,
    extend_schema,
)
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.autenticacao.api_key import AutenticacaoApiKey
from apps.core.diagnostico import registrar_falha
from apps.eol_autenticacao.api.views import JSONLegadoParser
from apps.eol_autenticacao.services.consulta_usuario import (
    UsuarioNaoEncontradoError,
    existe_email_em_outro_usuario,
)
from apps.eol_autenticacao_sgp.api.serializers import (
    AlterarEmailSGPRequestSerializer,
    AlterarSenhaSGPRequestSerializer,
    ConsultaPermissoesPerfilRequestSerializer,
    DadosAcessoSGPRequestSerializer,
    DadosAcessoSGPResponseSerializer,
    DadosUsuarioSerializer,
    ErroConsultaUsuariosSerializer,
    ObterResumoRequestSerializer,
    ObterResumoResponseSerializer,
    ReiniciarSenhaSGPRequestSerializer,
    ReiniciarSenhaSGPResponseSerializer,
    UsuarioExisteCoreSSORequestSerializer,
    ValidarEmailExistenteRequestSerializer,
)
from apps.eol_autenticacao_sgp.constants import CodigoReiniciarSenhaSGP
from apps.eol_autenticacao_sgp.services.alterar_senha import (
    AlterarSenhaError,
    ServicoAlterarSenha,
)
from apps.eol_autenticacao_sgp.services.autenticacao_sgp import (
    ConsultaPermissoesPerfilError,
    DadosAcessoSGPError,
    ServicoDadosAcessoSGP,
    ServicoDadosUsuario,
    ServicoPermissoesPerfil,
    alterar_email_usuario,
    atribuir_perfil_cj,
    reiniciar_senha_usuario,
    remover_perfil_cj,
    usuario_existe_coresso,
)
from apps.eol_autenticacao_sgp.services.consulta_usuario_sgp import (
    ConsultaUsuarioSGPService,
    ObterResumoError,
)
from apps.provedores.excecoes import (
    ConsultaUsuariosIndisponivelError,
    ContaNaoEncontradaError,
)

logger = logging.getLogger(__name__)

_MOTIVOS_ACESSO = {
    "integracao",
    "timeout",
    "emissao_recusada",
    "resposta_invalida",
}

_ERRO_SQL = (
    "Houve um problema na conexão com o banco do EOL. "
    "Por favor, contate a SME."
)

_ERRO_GERAL = (
    "Houve um comportamento inesperado do sistema. "
    "Por favor, contate a SME."
)


class PermissoesPerfilView(APIView):
    """Disponibiliza os códigos de permissão de um perfil SGP."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Autenticação SGP"],
        summary="Consultar permissões de um perfil",
        description="Retorna os códigos de permissão associados ao perfil.",
        parameters=[OpenApiParameter("perfil", OpenApiTypes.UUID, "path")],
        responses={
            200: {"type": "array", "items": {"type": "integer"}},
            204: OpenApiResponse(description="Perfil sem permissões."),
            400: OpenApiResponse(description="Perfil inválido."),
            401: OpenApiResponse(description="API Key ausente ou inválida."),
            502: OpenApiResponse(
                description="Falha na consulta de permissões."
            ),
            504: OpenApiResponse(description="Tempo de espera excedido."),
        },
    )
    def get(self, request: Request, perfil: str) -> Response:
        """Valida o perfil e consulta seus códigos de permissão.

        Args:
            request: Requisição HTTP recebida.
            perfil: GUID original do perfil no legado.

        Returns:
            Lista de inteiros, 204 quando vazia ou erro da consulta.
        """
        entrada = ConsultaPermissoesPerfilRequestSerializer(
            data={"perfil": perfil}
        )
        entrada.is_valid(raise_exception=True)
        try:
            permissoes = ServicoPermissoesPerfil().carregar(
                entrada.validated_data["perfil"]
            )
        except ConsultaPermissoesPerfilError as erro:
            registrar_falha(
                "permissoes_perfil_sgp",
                erro,
                motivo="timeout" if erro.status == 504 else "integracao",
            )
            return Response({"erro": str(erro)}, status=erro.status)
        return Response(permissoes) if permissoes else Response(status=204)


class DadosUsuarioView(APIView):
    """Disponibiliza a consulta de dados cadastrais do usuário."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Consulta os dados cadastrais de um usuário",
        responses={
            200: DadosUsuarioSerializer,
            204: OpenApiResponse(
                description="Dados do usuário não encontrados.",
            ),
            400: OpenApiResponse(
                response=OpenApiTypes.STR,
                description="Falha na consulta dos dados.",
            ),
            401: OpenApiResponse(
                description="API Key ausente ou inválida.",
            ),
        },
        tags=["Autenticação SGP"],
    )
    def get(self, request: Request, login: str) -> Response:
        """Consulta os dados cadastrais do usuário pelo login.

        Args:
            request: Requisição HTTP recebida.
            login: Login do usuário.

        Returns:
            Resposta HTTP com os dados ou o status correspondente.
        """
        servico = ServicoDadosUsuario()

        try:
            dados = servico.carregar(login)

        except Exception:
            logger.exception("Falha ao consultar os dados do usuário.")
            return Response(_ERRO_GERAL, status=400)

        if dados is None:
            return Response(status=204)

        serializer = DadosUsuarioSerializer(dados)
        return Response(serializer.data, status=200)


class ValidarEmailExistenteView(APIView):
    """Consulta se o e-mail pertence a outra conta no realm de identidade."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="sgp_validar_email_existente",
        parameters=[
            OpenApiParameter(
                "login",
                OpenApiTypes.STR,
                OpenApiParameter.PATH,
                description="RF ou CPF da conta.",
            ),
            OpenApiParameter(
                "email",
                OpenApiTypes.EMAIL,
                OpenApiParameter.PATH,
                description="E-mail completo",
            ),
        ],
        responses={
            200: OpenApiResponse(
                response=OpenApiTypes.BOOL,
                description="True apenas quando outra conta possuir o e-mail.",
            ),
            400: OpenApiResponse(
                response=OpenApiTypes.OBJECT,
                description="Parâmetros inválidos, com erros por campo.",
            ),
            401: OpenApiResponse(
                response=OpenApiTypes.OBJECT,
                description="API Key do gateway ausente ou inválida.",
            ),
            404: OpenApiResponse(
                response=ErroConsultaUsuariosSerializer,
                description="Login não encontrado no Keycloak.",
            ),
            502: OpenApiResponse(
                response=ErroConsultaUsuariosSerializer,
                description="Provedor de identidade indisponível.",
            ),
        },
        tags=["Autenticação SGP"],
    )
    def get(self, request: Request, login: str, email: str) -> Response:
        """Valida a entrada e converte o resultado do serviço para HTTP.

        Reimplementa a rota
        `GET /api/AutenticacaoSgp/{login}/validarEmailExistente/{email}/`
        do legado.

        Args:
            request: Requisição HTTP do DRF.
            login: RF ou CPF do usuário que deve ser excluído da busca.
            email: E-mail completo a consultar.
        Returns:
            Response: True se outra conta possuir o e-mail;
        """
        entrada = ValidarEmailExistenteRequestSerializer(
            data={"login": login, "email": email}
        )
        entrada.is_valid(raise_exception=True)
        try:
            email_existe = existe_email_em_outro_usuario(
                login=entrada.validated_data["login"],
                email=entrada.validated_data["email"],
            )
        except UsuarioNaoEncontradoError as exc:
            return Response({"erro": str(exc)}, status=404)
        except ConsultaUsuariosIndisponivelError as exc:
            return Response({"erro": str(exc)}, status=502)

        return Response(email_existe)


def _obter_parametro_query(
    request: Request,
    nome: str,
) -> str | None:
    """Obtém o primeiro valor de um parâmetro de consulta.

    Args:
        request: Requisição HTTP recebida.
        nome: Nome do parâmetro de consulta.

    Returns:
        Primeiro valor encontrado ou None quando ausente.
    """
    for chave, valores in request.query_params.lists():
        if chave.casefold() == nome.casefold() and valores:
            return cast(str, valores[0])

    return None


class DadosAcessoSGPView(APIView):
    """Disponibiliza os dados de acesso no contrato legado do SGP."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    renderer_classes = [JSONRenderer]

    @extend_schema(
        tags=["Autenticação SGP"],
        summary="Consultar dados de acesso do SGP",
        description=(
            "Consulta a identidade, os dados administrativos e as "
            "concessões do perfil para emitir o JWT legado do SGP."
        ),
        request=None,
        parameters=[
            OpenApiParameter(
                "login",
                OpenApiTypes.STR,
                OpenApiParameter.PATH,
                description="RF ou CPF.",
            ),
            OpenApiParameter(
                "perfil",
                OpenApiTypes.UUID,
                OpenApiParameter.PATH,
                description="GUID original do perfil no legado.",
            ),
            OpenApiParameter(
                "loginAdm",
                OpenApiTypes.STR,
                OpenApiParameter.QUERY,
                required=False,
                description="Login do administrador de suporte.",
            ),
            OpenApiParameter(
                "nomeAdm",
                OpenApiTypes.STR,
                OpenApiParameter.QUERY,
                required=False,
                description="Nome do administrador de suporte.",
            ),
        ],
        responses={
            200: DadosAcessoSGPResponseSerializer,
            204: OpenApiResponse(
                description="Nenhum dado de acesso retornado.",
            ),
            (400, "application/json"): OpenApiResponse(
                response={
                    "oneOf": [
                        {"type": "string"},
                        {"type": "object"},
                    ]
                },
                description="Parâmetros inválidos ou falha na consulta.",
            ),
            401: OpenApiResponse(
                description="API Key ausente ou inválida.",
            ),
        },
    )
    def get(
        self,
        request: Request,
        login: str,
        perfil: str,
    ) -> Response:
        """Consulta os dados de acesso do usuário para o perfil informado.

        Args:
            request: Requisição HTTP recebida pelo gateway.
            login: Login da conta informado na rota.
            perfil: UUID do perfil informado na rota.

        Returns:
            HTTP 200 com token, expiração e permissões, HTTP 204
            quando não houver retorno do serviço ou HTTP 400
            quando ocorrer uma falha na autorização.

        Raises:
            ValidationError: Se os parâmetros da consulta forem inválidos.
        """
        if not login.strip():
            return Response(
                "Login obrigatório",
                status=status.HTTP_400_BAD_REQUEST,
            )

        entrada = DadosAcessoSGPRequestSerializer(
            data={
                "login": login,
                "perfil": perfil.strip(),
                "loginAdm": _obter_parametro_query(request, "loginAdm"),
                "nomeAdm": _obter_parametro_query(request, "nomeAdm"),
            }
        )
        entrada.is_valid(raise_exception=True)

        try:
            dados = ServicoDadosAcessoSGP().carregar(**entrada.validated_data)

            if dados is None:
                return Response(status=status.HTTP_204_NO_CONTENT)

            return Response(DadosAcessoSGPResponseSerializer(dados).data)

        except DadosAcessoSGPError as erro:
            motivo = str(erro)
            if motivo == "usuario_nao_encontrado":
                logger.warning("Falha na autorização do SGP (%s).", motivo)
            else:
                registrar_falha(
                    "dados_acesso_sgp",
                    erro,
                    motivo=(
                        motivo if motivo in _MOTIVOS_ACESSO else "inesperado"
                    ),
                )

        except Exception as erro:
            registrar_falha("dados_acesso_sgp", erro, motivo="inesperado")

        return Response(
            _ERRO_GERAL,
            status=status.HTTP_400_BAD_REQUEST,
        )


class AlterarEmailSGPView(APIView):
    """Disponibiliza a alteração de e-mail no contrato legado do SGP."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    parser_classes = [FormParser, MultiPartParser]

    @extend_schema(
        summary="Alterar o e-mail de um usuário",
        request=AlterarEmailSGPRequestSerializer,
        responses={
            200: OpenApiResponse(
                description="Solicitação concluída com sucesso.",
            ),
            400: OpenApiResponse(
                response=OpenApiTypes.ANY,
                description="Parâmetros inválidos ou falha na alteração.",
            ),
            401: OpenApiResponse(
                description="API Key ausente ou inválida.",
            ),
        },
        tags=["Autenticação SGP"],
    )
    def post(self, request: Request) -> Response:
        """Altera o e-mail do usuário informado.

        Args:
            request: Requisição HTTP contendo usuário e e-mail.

        Returns:
            Resposta HTTP conforme o resultado da operação.
        """
        formulario = cast(Mapping[str, object], request.data)

        dados = {chave.lower(): valor for chave, valor in formulario.items()}

        entrada = AlterarEmailSGPRequestSerializer(
            data={
                chave: dados[chave.lower()]
                for chave in ("Usuario", "Email")
                if chave.lower() in dados
            }
        )
        entrada.is_valid(raise_exception=True)

        try:
            alterar_email_usuario(
                **entrada.validated_data,
            )
        except Exception:
            logger.exception("Falha ao alterar o e-mail do usuário.")
            return Response(_ERRO_GERAL, status=400)

        return Response(status=200)


class UsuarioExisteCoreSSOView(APIView):
    """Disponibiliza a consulta de existência de um usuário."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    parser_classes = [FormParser, MultiPartParser]

    @extend_schema(
        summary="Verificar se um usuário existe",
        request=UsuarioExisteCoreSSORequestSerializer,
        responses={
            200: OpenApiResponse(
                description="Usuário encontrado.",
            ),
            400: OpenApiResponse(
                response=OpenApiTypes.STR,
                description="Login inválido ou falha na consulta.",
            ),
            401: OpenApiResponse(
                description="API Key ausente ou inválida.",
            ),
            404: OpenApiResponse(
                description="Usuário não encontrado.",
            ),
        },
        tags=["Autenticação SGP"],
    )
    def post(self, request: Request) -> Response:
        """Verifica se o usuário informado existe.

        Args:
            request: Requisição HTTP contendo o login.

        Returns:
            Resposta HTTP indicando a existência do usuário.
        """
        formulario = cast(Mapping[str, object], request.data)

        dados = {chave.lower(): valor for chave, valor in formulario.items()}

        entrada = UsuarioExisteCoreSSORequestSerializer(data=dados)

        if not entrada.is_valid():
            return Response("O usuário é obrigatorio", status=400)

        try:
            existe = usuario_existe_coresso(
                login=entrada.validated_data["usuario"],
            )
        except Exception:
            logger.exception("Falha ao consultar a existência do usuário.")
            return Response(_ERRO_GERAL, status=400)

        return Response(status=200 if existe else 404)


class ReiniciarSenhaSGPView(APIView):
    """Disponibiliza o reinício de senha no contrato legado do SGP."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    parser_classes = [FormParser, MultiPartParser]

    @extend_schema(
        summary="Reiniciar a senha de um usuário",
        request=ReiniciarSenhaSGPRequestSerializer,
        responses={
            200: ReiniciarSenhaSGPResponseSerializer,
            400: OpenApiResponse(
                response=OpenApiTypes.ANY,
                description="Parâmetros inválidos ou falha no processo.",
            ),
            401: OpenApiResponse(
                description="API Key ausente ou inválida.",
            ),
        },
        tags=["Autenticação SGP"],
    )
    def post(self, request: Request) -> Response:
        """Reinicia a senha do usuário informado.

        Args:
            request: Requisição HTTP contendo o login do usuário.

        Returns:
            Resposta HTTP conforme o resultado da operação.
        """
        formulario = cast(Mapping[str, object], request.data)

        dados = {chave.lower(): valor for chave, valor in formulario.items()}

        entrada = ReiniciarSenhaSGPRequestSerializer(data=dados)
        entrada.is_valid(raise_exception=True)

        try:
            retorno = reiniciar_senha_usuario(
                **entrada.validated_data,
            )
        except Exception:
            logger.exception("Falha ao reiniciar a senha do usuário.")
            return Response(_ERRO_GERAL, status=400)

        if retorno.codigo == CodigoReiniciarSenhaSGP.USUARIO_NAO_ENCONTRADO:
            return Response(
                _ERRO_GERAL,
                status=status.HTTP_400_BAD_REQUEST,
            )
        resposta = ReiniciarSenhaSGPResponseSerializer(
            data={"codigoRf": retorno.mensagem}
        )
        resposta.is_valid(raise_exception=True)
        return Response(status=200, data=resposta.data)


class AtribuirPerfilCJView(APIView):
    """Disponibiliza a atribuição do perfil Professor CJ."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, JSONLegadoParser]
    renderer_classes = [JSONRenderer]

    @extend_schema(
        summary="Atribuir o perfil Professor CJ",
        description=(
            "Atribui o perfil Professor CJ ao usuário identificado "
            "pelo UUID do CoreSSO, quando ainda não estiver vinculado."
        ),
        request={
            "application/json": {
                "type": "string",
                "example": "996268ee-39e3-e199-a791-00155d02e799",
            },
            "application/json-patch+json": {
                "type": "string",
                "example": "996268ee-39e3-e199-a791-00155d02e799",
            },
        },
        responses={
            200: OpenApiResponse(
                description="Perfil atribuído ou já vinculado ao usuário.",
            ),
            400: OpenApiResponse(
                response=OpenApiTypes.STR,
                description="Identificador inválido ou falha na atribuição.",
            ),
            401: OpenApiResponse(
                description="API Key ausente ou inválida.",
            ),
        },
        tags=["Autenticação SGP"],
    )
    def post(self, request: Request) -> Response:
        """Valida o identificador e atribui o perfil Professor CJ.

        Args:
            request: Requisição HTTP contendo o UUID como string JSON.

        Returns:
            HTTP 200 sem corpo quando concluída a atribuição,
            ou HTTP 400 com a mensagem correspondente à falha.
        """
        dados: object = request.data

        if dados is None or (isinstance(dados, str) and not dados.strip()):
            return Response(
                "È obrigatorio informar o id do usuário",
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(dados, str):
            return Response(
                _ERRO_GERAL,
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            usuario_id = UUID(dados.strip())
        except ValueError:
            return Response(
                _ERRO_GERAL,
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not usuario_id.int:
            return Response(
                _ERRO_SQL,
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            atribuir_perfil_cj(usuario_id)

        except ContaNaoEncontradaError:
            return Response(
                _ERRO_SQL,
                status=status.HTTP_400_BAD_REQUEST,
            )

        except Exception:
            logger.exception("Falha ao atribuir o perfil Professor CJ.")
            return Response(
                _ERRO_GERAL,
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(status=status.HTTP_200_OK)


class AlterarSenhaSGPView(APIView):
    """Disponibiliza a troca de senha conforme regra do legado."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    parser_classes = [FormParser]

    _RECUSAS_ALTERAR_SENHA = {
        "usuario_nao_encontrado": (
            status.HTTP_401_UNAUTHORIZED,
            "Usuário ou senha incorretos.",
        ),
        "senha_no_historico": (
            status.HTTP_401_UNAUTHORIZED,
            "A nova senha não pode ser uma das ultimas 5 anteriores",
        ),
        "senha_fora_politica": (
            status.HTTP_401_UNAUTHORIZED,
            "A nova senha não atende a política de segurança.",
        ),
        "senha_padrao": (
            status.HTTP_401_UNAUTHORIZED,
            "A nova senha não pode ser uma senha padrão",
        ),
        "integracao": (
            status.HTTP_400_BAD_REQUEST,
            _ERRO_GERAL,
        ),
        "timeout": (
            status.HTTP_400_BAD_REQUEST,
            _ERRO_GERAL,
        ),
    }
    _SCHEMA_ERRO_DETAIL = {
        "type": "object",
    }

    @extend_schema(
        summary="Alterar a senha de um usuário",
        description=("Define uma senha permanente para uma conta ativa. "),
        request=AlterarSenhaSGPRequestSerializer,
        responses={
            200: OpenApiResponse(
                description="Senha alterada com sucesso. Resposta sem corpo.",
            ),
            400: OpenApiResponse(
                response={
                    "oneOf": [
                        {"type": "string"},
                        _SCHEMA_ERRO_DETAIL,
                    ]
                },
                description=(
                    "Formulário inválido (erros por campo) ou falha técnica, "
                    "inclusive timeout (string JSON)."
                ),
            ),
            401: OpenApiResponse(
                response={
                    "oneOf": [
                        {"type": "string"},
                        _SCHEMA_ERRO_DETAIL,
                    ]
                },
                description=(
                    "Conta ausente ou inativa, senha padrão, senha no "
                    "histórico ou fora da política (string JSON). API Key "
                    "ausente ou inválida (objeto com detail)."
                ),
            ),
        },
        tags=["Autenticação SGP"],
    )
    def post(self, request: Request) -> Response:
        entrada = AlterarSenhaSGPRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            ServicoAlterarSenha().alterar(
                login=entrada.validated_data["login"],
                senha=entrada.validated_data["senha"],
            )
            return Response(status=status.HTTP_200_OK)
        except AlterarSenhaError as erro:
            status_http, mensagem = self._RECUSAS_ALTERAR_SENHA.get(
                erro.motivo, (status.HTTP_400_BAD_REQUEST, _ERRO_GERAL)
            )
            return Response(mensagem, status=status_http)
        except Exception:
            return Response(_ERRO_GERAL, status=status.HTTP_400_BAD_REQUEST)


class RemoverPerfilCJView(APIView):
    """Disponibiliza a remoção do perfil Professor CJ."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, JSONLegadoParser]
    renderer_classes = [JSONRenderer]

    @extend_schema(
        summary="Remover o perfil Professor CJ",
        description=(
            "Remove o perfil Professor CJ do usuário identificado "
            "pelo UUID do CoreSSO, quando estiver vinculado."
        ),
        request={
            "application/json": {
                "type": "string",
                "example": "996268ee-39e3-e199-a791-00155d02e799",
            },
            "application/json-patch+json": {
                "type": "string",
                "example": "996268ee-39e3-e199-a791-00155d02e799",
            },
        },
        responses={
            200: OpenApiResponse(
                description="Perfil removido ou não vinculado.",
            ),
            400: OpenApiResponse(
                response=OpenApiTypes.STR,
                description="Identificador inválido ou falha na remoção.",
            ),
            401: OpenApiResponse(
                description="API Key ausente ou inválida.",
            ),
        },
        tags=["Autenticação SGP"],
    )
    def post(self, request: Request) -> Response:
        """Valida o identificador e removeo perfil Professor CJ.

        Args:
            request: Requisição HTTP contendo o UUID como string JSON.

        Returns:
            HTTP 200 sem corpo quando concluída a remoção,
            ou HTTP 400 quando ocorrer uma falha.
        """
        dados: object = request.data

        if dados is None or (isinstance(dados, str) and not dados.strip()):
            return Response(
                "È obrigatorio informar o id do usuário",
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(dados, str):
            return Response(
                _ERRO_GERAL,
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            usuario_id = UUID(dados.strip())
        except ValueError:
            return Response(
                _ERRO_GERAL,
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            remover_perfil_cj(usuario_id)

        except Exception:
            logger.exception("Falha ao remover o perfil Professor CJ.")
            return Response(
                _ERRO_GERAL,
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(status=status.HTTP_200_OK)


class ObterResumoView(APIView):
    """Consulta o resumo cadastral e provisiona a conta quando necessário."""

    authentication_classes = [AutenticacaoApiKey]
    permission_classes = [IsAuthenticated]
    renderer_classes = [JSONRenderer]

    @extend_schema(
        summary="Consultar o resumo cadastral do usuário",
        description=(
            "Consulta a conta pelo login. Para RF ou CPF sem conta, "
            "consulta o MS Professores e provisiona o cadastro elegível."
        ),
        parameters=[
            OpenApiParameter(
                "login",
                OpenApiTypes.STR,
                OpenApiParameter.PATH,
                description="Login cadastrado, RF ou CPF.",
            ),
        ],
        responses={
            200: ObterResumoResponseSerializer,
            204: OpenApiResponse(description="Cadastro elegível ausente."),
            400: OpenApiResponse(
                response=OpenApiTypes.STR,
                description="Login inválido ou falha na consulta.",
            ),
            401: OpenApiResponse(
                description="API Key ausente ou inválida.",
            ),
        },
        tags=["Autenticação SGP"],
    )
    def get(self, request: Request, login: str) -> Response:
        """Valida o login e responde conforme o contrato de resumo do SGP."""
        entrada = ObterResumoRequestSerializer(data={"login": login})
        if not entrada.is_valid():
            return Response(_ERRO_GERAL, status=status.HTTP_400_BAD_REQUEST)

        try:
            dados = ConsultaUsuarioSGPService().obter_resumo_usuario(
                login=entrada.validated_data["login"]
            )
        except ObterResumoError as erro:
            logger.warning(
                "Falha ao obter o resumo do usuário: %s", erro.motivo
            )
            return Response(_ERRO_GERAL, status=status.HTTP_400_BAD_REQUEST)
        if dados is None:
            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response(ObterResumoResponseSerializer(dados).data)
