"""Caminhos completos dos endpoints legados de autenticação do SGP."""

from django.urls import path

from apps.eol_autenticacao_sgp.api.views import (
    DadosAcessoSGPView,
    DadosUsuarioView,
    PermissoesPerfilView,
    ValidarEmailExistenteView,
)

urlpatterns = [
    path(
        "CarregarDadosAcesso/usuarios/<str:login>/perfis/<str:perfil>",
        DadosAcessoSGPView.as_view(),
        name="eol-autenticacao-sgp-dados-acesso",
    ),
    path(
        "CarregarPermissoesPorPerfil/<str:perfil>",
        PermissoesPerfilView.as_view(),
        name="eol-autenticacao-sgp-permissoes-perfil",
    ),
    path(
        "<str:login>/ValidarEmailExistente/<str:email>",
        ValidarEmailExistenteView.as_view(),
        name="validar-email-existente",
    ),
    path(
        "<str:login>/dados/",
        DadosUsuarioView.as_view(),
        name="eol-autenticacao-sgp-dados-usuario",
    ),
]
