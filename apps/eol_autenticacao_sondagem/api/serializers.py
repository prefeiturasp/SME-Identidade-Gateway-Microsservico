"""Contratos HTTP da consulta de acesso da Sondagem."""

from datetime import UTC

from rest_framework import serializers

_AJUDA_LOGIN = "RF, CPF ou login do usuário."

class AutorizacaoSondagemRequestSerializer(serializers.Serializer):
    """Valida o GUID recebido no caminho da consulta."""

    login = serializers.CharField(
        required=True,
        help_text =_AJUDA_LOGIN
    )

    perfil = serializers.UUIDField(
        required=True,
        help_text="UUID do perfil consultado",

    )


class AutorizacaoSondagemResponseSerializer(serializers.Serializer):
    """Representa os dados de acesso no formato esperado pela Sondagem."""

    token = serializers.CharField()
    dataExpiracaoToken = serializers.DateTimeField(
        source="data_expiracao_token",
        default_timezone=UTC
    )
    permissoes = serializers.ListField(
        child=serializers.IntegerField()
    )

