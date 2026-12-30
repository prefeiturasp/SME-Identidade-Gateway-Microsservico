"""Caminhos completos dos endpoints legados de autenticação do SGP."""

from django.urls import path

from apps.eol_autenticacao_sgp.api.views import (
    AlterarEmailSGPView,
    AlterarSenhaSGPView,
    AtribuirPerfilCJView,
    DadosAcessoSGPView,
    DadosUsuarioView,
    ObterResumoView,
    PermissoesPerfilView,
    ReiniciarSenhaSGPView,
    RemoverPerfilCJView,
    UsuarioExisteCoreSSOView,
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
    path(
        "AlterarEmail",
        AlterarEmailSGPView.as_view(),
        name="eol-autenticacao-sgp-alterar-email",
    ),
    path(
        "UsuarioExisteCoreSSO",
        UsuarioExisteCoreSSOView.as_view(),
        name="eol-autenticacao-sgp-usuario-existe-coresso",
    ),
    path(
        "ReiniciarSenha",
        ReiniciarSenhaSGPView.as_view(),
        name="eol-autenticacao-sgp-reiniciar-senha",
    ),
    path(
        "AtribuirPerfilCJ",
        AtribuirPerfilCJView.as_view(),
        name="eol-autenticacao-sgp-atribuir-perfil-cj",
    ),
    path(
        "RemoverPerfilCJ",
        RemoverPerfilCJView.as_view(),
        name="eol-autenticacao-sgp-remover-perfil-cj",
    ),
    path(
        "AlterarSenha",
        AlterarSenhaSGPView.as_view(),
        name="eol-autenticacao-sgp-alterar-senha",
    ),
    path(
        "<str:login>/obter/resumo",
        ObterResumoView.as_view(),
        name="eol-autenticacao-sgp-obter-resumo",
    ),
]
