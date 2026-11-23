"""Contratos de entrada e saída da autenticação legada."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers


@extend_schema_field({"type": "string", "example": ""})
class TextoSemValorInicial(serializers.CharField):
    """Campo obrigatório exibido sem preenchimento inicial no Swagger."""
