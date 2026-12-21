"""Rotas de compatibilidade com a autenticação da Sondagem."""

from django.urls import path

from apps.eol_autenticacao_sondagem.api.views import (
    AutorizacaoSondagemView,
)

app_name = "eol_autenticacao_sondagem"

urlpatterns = [
    path(
        "dados-acesso/usuario/<str:login>/perfil/<str:perfil>",
        AutorizacaoSondagemView.as_view(),
        name="autorizacao_sondagem",
    ),
]
