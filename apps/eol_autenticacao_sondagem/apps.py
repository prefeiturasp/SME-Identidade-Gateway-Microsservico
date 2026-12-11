"""Configuração da compatibilidade com a autenticação da Sondagem."""

from django.apps import AppConfig


class EolAutenticacaoSondagemConfig(AppConfig):
    """Registra a aplicação da Sondagem no Django."""

    name = "apps.eol_autenticacao_sondagem"
    label = "eol_autenticacao_sondagem"
