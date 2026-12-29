"""Contratos de entrada e saída da autenticação legada do SGP."""

from datetime import UTC
from typing import Any

from rest_framework import serializers

from apps.eol_autenticacao.api.serializers import TextoSemValorInicial


class ConsultaPermissoesPerfilRequestSerializer(serializers.Serializer):
    """Valida o GUID do perfil utilizado na consulta de permissões."""

    perfil = serializers.UUIDField()


class ValidarEmailExistenteRequestSerializer(serializers.Serializer):
    """Valida os parâmetros de caminho da consulta de e-mail."""

    login = serializers.CharField(
        help_text="RF ou CPF do usuário a excluir da busca."
    )
    email = serializers.EmailField(help_text="E-mail completo a consultar.")


class ErroConsultaUsuariosSerializer(serializers.Serializer):
    """Erro de identificação do usuário ou de consulta ao provedor."""

    erro = serializers.CharField()


class DadosUsuarioSerializer(serializers.Serializer):
    """Serializa os dados cadastrais de um usuário."""

    cpf = serializers.CharField(
        allow_null=True,
        allow_blank=True,
        trim_whitespace=False,
        read_only=True,
    )
    nome = serializers.CharField(
        allow_null=True,
        allow_blank=True,
        trim_whitespace=False,
        read_only=True,
    )
    codigoRf = serializers.CharField(
        allow_null=True,
        read_only=True,
    )
    email = serializers.CharField(
        allow_null=True,
        allow_blank=True,
        trim_whitespace=False,
        read_only=True,
    )
    dreCodigo = serializers.CharField(
        allow_null=True,
        read_only=True,
    )
    emailValido = serializers.BooleanField(
        read_only=True,
    )


class DadosAcessoSGPRequestSerializer(serializers.Serializer):
    """Valida os parâmetros da consulta legada de dados de acesso."""

    login = serializers.CharField(
        required=True,
        trim_whitespace=False,
        help_text="RF ou CPF.",
    )
    perfil = serializers.UUIDField(
        required=True,
        help_text="UUID do perfil consultado.",
    )
    loginAdm = serializers.CharField(
        source="login_adm",
        required=False,
        allow_blank=True,
        allow_null=True,
        trim_whitespace=False,
        default=None,
        help_text="Login do administrador de suporte.",
    )
    nomeAdm = serializers.CharField(
        source="nome_adm",
        required=False,
        allow_blank=True,
        allow_null=True,
        trim_whitespace=False,
        default=None,
        help_text="Nome do administrador de suporte.",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Normaliza os parâmetros administrativos ausentes.

        Args:
            attrs: Campos previamente validados pelo serializer.

        Returns:
            Parâmetros normalizados, considerando valores vazios ou
            compostos apenas por espaços como ausentes.
        """
        for campo in ("login_adm", "nome_adm"):
            valor = attrs.get(campo)

            if isinstance(valor, str) and not valor.strip():
                attrs[campo] = None

        return attrs


class DadosAcessoSGPResponseSerializer(serializers.Serializer):
    """Representa os dados de acesso no formato esperado pelo SGP."""

    token = serializers.CharField()

    dataExpiracaoToken = serializers.DateTimeField(
        source="data_expiracao_token",
        default_timezone=UTC,
    )

    permissoes = serializers.ListField(
        child=serializers.IntegerField(),
    )


class AlterarEmailSGPRequestSerializer(serializers.Serializer):
    """Valide os parâmetros para alteração de e-mail no SGP."""

    Usuario = TextoSemValorInicial(
        source="login",
        required=True,
        error_messages={
            "required": "É necessario informar o usuário",
            "blank": "É necessario informar o usuário",
        },
    )
    Email = TextoSemValorInicial(
        source="email",
        required=True,
        error_messages={
            "required": "É necessario informar o novo e-mail",
            "blank": "É necessario informar o novo e-mail",
        },
    )


class UsuarioExisteCoreSSORequestSerializer(serializers.Serializer):
    """Valide o usuário para a consulta de existência."""

    usuario = TextoSemValorInicial(required=True)


class ReiniciarSenhaSGPRequestSerializer(serializers.Serializer):
    """Valida os parâmetros para reiniciar senha."""

    login = TextoSemValorInicial(
        required=True,
        error_messages={
            "required": "Login obrigatório",
            "blank": "Login obrigatório",
        },
    )


class ReiniciarSenhaSGPResponseSerializer(serializers.Serializer):
    """Representa os dados de sucesso no formato esperado pelo SGP."""

    codigoRf = serializers.CharField(allow_null=True)


class AlterarSenhaSGPRequestSerializer(serializers.Serializer):
    """Valida o formulário de alteração de senha do SGP."""

    login = serializers.CharField(
        required=True,
        help_text="Login cadastrado do usuário, normalmente RF ou CPF.",
        max_length=20,
    )
    senha = serializers.CharField(
        required=True,
        help_text="Nova senha definitiva.",
        max_length=100,
        trim_whitespace=False,
        write_only=True,
    )


class ObterResumoRequestSerializer(serializers.Serializer):
    """Valida o login informado na rota de resumo SGP."""

    login = serializers.CharField(
        required=True,
        trim_whitespace=False,
        help_text="Login cadastrado, RF ou CPF.",
    )


class ObterResumoResponseSerializer(serializers.Serializer):
    """Representa o resumo no formato legado do SGP."""

    id = serializers.UUIDField(
        read_only=True, help_text="UUID de compatibilidade com o CoreSSO."
    )
    nome = serializers.CharField(allow_blank=True, read_only=True)
    numeroDocumento = serializers.CharField(
        source="numero_documento", allow_null=True, read_only=True
    )
    login = serializers.CharField(read_only=True)
