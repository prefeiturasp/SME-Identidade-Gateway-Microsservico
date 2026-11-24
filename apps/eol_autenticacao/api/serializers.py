"""Contratos de entrada e saída da autenticação legada."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers


@extend_schema_field({"type": "string", "example": ""})
class TextoSemValorInicial(serializers.CharField):
    """Campo obrigatório exibido sem preenchimento inicial no Swagger."""


class ValidarLoginRequestSerializer(serializers.Serializer):
    """Serializador para validar o login do usuário."""

    login = serializers.CharField(
        required=True,
        help_text="Login cadastrado do usuário, normalmente RF ou CPF.",
        max_length=20,
    )


class AutenticarSemSenhaResponseSerializer(serializers.Serializer):
    """Representa os dados do usuário no contrato de autenticação EOL."""

    usuarioId = serializers.UUIDField(
        source="usuario_id",
        help_text="UUID da conta no CoreSSO.",
    )
    status = serializers.ChoiceField(
        choices=[(1, "Ativo"), (5, "Senha expirada")],
        help_text="Situação no CoreSSO. O código 5 exige atualizar a senha.",
    )
    nome = serializers.CharField(
        allow_blank=True,
        help_text="Nome completo do usuário.",
    )
    codigoRf = serializers.CharField(
        source="codigo_rf",
        help_text="RF cadastrado ou o login quando o RF estiver ausente.",
    )
