"""Testes da confirmação interna de conta no gateway."""

from unittest.mock import patch

import pytest
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.provedores.contratos import UsuarioIdentidade
from apps.provedores.excecoes import ProvedorIndisponivelError

_PROVEDOR = (
    "apps.eol_autenticacao.services.consulta_usuario.obter_provedor_identidade"
)
_DADOS = {"id_conta": "id-do-provedor", "login": "usuario"}


@pytest.mark.parametrize(
    ("identificador", "ativo", "esperado"),
    [
        ("id-do-provedor", True, True),
        ("id-do-provedor", False, False),
        ("outra-conta", True, False),
        (None, False, False),
    ],
)
@override_settings(API_KEY="gateway", API_KEY_HEADER="X-Chave")
def test_confirma_conta_ativa(
    identificador: str | None, ativo: bool, esperado: bool
) -> None:
    """Aceita a API key padrão e confirma somente a mesma conta ativa.

    Args:
        identificador: ID devolvido pelo provedor ou None para conta ausente.
        ativo: Estado de ativação da conta simulada.
        esperado: Valor esperado no campo ``valida`` da resposta.
    """
    conta = (
        UsuarioIdentidade(identificador, "usuario", "", None, ativo)
        if identificador is not None
        else None
    )
    with patch(_PROVEDOR) as provedor:
        buscar = provedor.return_value.buscar_usuario_por_login
        buscar.return_value = conta
        resposta = APIClient().post(
            reverse("eol_autenticacao:validar-conta"),
            _DADOS,
            format="json",
            HTTP_X_CHAVE="gateway",
        )
    buscar.assert_called_once_with("usuario")
    assert resposta.status_code == 200
    assert resposta.json() == {"valida": esperado}


@pytest.mark.parametrize("chave", ["", "incorreta"])
@override_settings(API_KEY="gateway")
def test_exige_chave_padrao(chave: str) -> None:
    """Bloqueia a consulta ao provedor quando a autenticação falha.

    Args:
        chave: Valor enviado no cabeçalho de autenticação.
    """
    with patch(_PROVEDOR) as provedor:
        resposta = APIClient().post(
            reverse("eol_autenticacao:validar-conta"),
            _DADOS,
            format="json",
            HTTP_X_API_KEY=chave,
        )
    provedor.assert_not_called()
    assert resposta.status_code == 401


@override_settings(API_KEY="gateway")
def test_provedor_indisponivel() -> None:
    """Distingue falha técnica de conta inválida."""
    with patch(_PROVEDOR, side_effect=ProvedorIndisponivelError):
        resposta = APIClient().post(
            reverse("eol_autenticacao:validar-conta"),
            _DADOS,
            format="json",
            HTTP_X_API_KEY="gateway",
        )
    assert resposta.status_code == 503
