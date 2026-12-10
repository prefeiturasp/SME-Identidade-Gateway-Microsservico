"""Caminhos completos dos endpoints legados de autenticação."""

from django.urls import path, re_path

from apps.eol_autenticacao.api.views import (
    AlterarSenhaView,
    AutenticacaoExternaView,
    AutenticacaoSemSenhaView,
    AutenticacaoView,
    RecuperarSenhaView,
    ValidarContaView,
    ValidarTokenView,
)

app_name = "eol_autenticacao"

urlpatterns = [
    path("conta/validar/",
        ValidarContaView.as_view(),
        name="validar-conta"),
    path(
        "RecuperarSenha/usuario",
        RecuperarSenhaView.as_view(),
        name="recuperar-senha",
    ),
    path(
        "RecuperarSenha/token/validar",
        ValidarTokenView.as_view(),
        name="validar-token-recuperacao",
    ),
    re_path(
        r"^AlterarSenha/?$", AlterarSenhaView.as_view(), name="alterar-senha"
    ),
    path(
        "externa/",
        AutenticacaoExternaView.as_view(),
        name="eol-autenticacao-externa",
    ),
    path(
        "AutenticarSemSenha/<str:login>",
        AutenticacaoSemSenhaView.as_view(),
        name="autenticar-sem-senha",
    ),
    path(
        "Autenticar/",
        AutenticacaoView.as_view(),
        name="autenticar",
    ),
]
