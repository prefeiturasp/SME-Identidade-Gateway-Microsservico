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
        help_text="RF ou CPF do usuário.",
        max_length=20,
    )
