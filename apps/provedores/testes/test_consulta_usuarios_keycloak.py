"""Testes do adaptador do contrato de consulta para o Keycloak."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from keycloak.exceptions import (
    KeycloakAuthenticationError,
    KeycloakConnectionError,
    KeycloakError,
    KeycloakGetError,
)

from apps.provedores.contratos import ProvedorIdentidade
from apps.provedores.excecoes import ConsultaUsuariosIndisponivelError
from apps.provedores.keycloak import ProvedorKeycloak
from apps.provedores.services.consulta_usuario import consultar_dados_usuario


@pytest.mark.parametrize(
    ("login", "buscas_sem_resultado"),
    [
        ("username", 0),
        ("1234567", 1),
        ("12345678900", 2),
        ("usuario@example.com", 3),
    ],
)
@patch("apps.provedores.keycloak.obter_admin_keycloak")
def test_resolve_login_e_consulta_email_com_o_mesmo_cliente(
    obter_admin: MagicMock, login: str, buscas_sem_resultado: int
) -> None:
    """Inclui contas inativas e consulta e-mail sem limitar os resultados."""
    conta = {"id": "conta-atual", "username": "username"}
    outra = {
        "id": "outra-conta",
        "enabled": False,
        "emailVerified": False,
    }
    admin = obter_admin.return_value
    admin.get_users.side_effect = [[]] * buscas_sem_resultado + [
        [conta],
        [conta, outra],
    ]
    consulta = ProvedorKeycloak()
    obter_admin.assert_not_called()

    assert consulta.obter_id_por_login(login) == "conta-atual"
    assert consulta.listar_ids_por_email("Email+SGP@Example.com") == [
        "conta-atual",
        "outra-conta",
    ]

    consulta.alterar_senha("conta-atual", "NovaSenha123")

    obter_admin.assert_called_once_with(max_retries=0)
    admin.set_user_password.assert_called_once_with(
        user_id="conta-atual", password="NovaSenha123", temporary=False
    )
    admin.get_users.assert_called_with(
        query={"email": "Email+SGP@Example.com", "exact": True}
    )


@patch("apps.provedores.keycloak.obter_admin_keycloak")
def test_usuario_e_email_ausentes_nao_sao_falhas_do_provedor(
    obter_admin: MagicMock,
) -> None:
    """Ausência de resultados mantém os retornos do contrato."""
    obter_admin.return_value.get_users.return_value = []
    consulta = ProvedorKeycloak()

    assert consulta.obter_id_por_login("inexistente") is None
    assert consulta.listar_ids_por_email("livre@example.com") == []


@pytest.mark.parametrize(
    ("etapa", "erro"),
    [
        ("cliente", KeycloakAuthenticationError("credencial interna")),
        ("login", KeycloakGetError("consulta falhou", response_code=404)),
        ("email", KeycloakConnectionError("timeout")),
        ("dados", KeycloakGetError("consulta falhou", response_code=503)),
    ],
)
@patch("apps.provedores.keycloak.obter_admin_keycloak")
def test_traduz_falhas_do_sdk_para_o_contrato_da_aplicacao(
    obter_admin: MagicMock, etapa: str, erro: KeycloakError
) -> None:
    """Traduz erros na criação do cliente e nas consultas."""
    if etapa == "cliente":
        obter_admin.side_effect = erro
    else:
        obter_admin.return_value.get_users.side_effect = erro
    consulta = ProvedorKeycloak()

    with pytest.raises(ConsultaUsuariosIndisponivelError) as falha:
        if etapa == "email":
            consulta.listar_ids_por_email("teste@example.com")
        elif etapa == "dados":
            consulta.consultar_dados_usuario("1234567")
        else:
            consulta.obter_id_por_login("1234567")

    assert falha.value.__cause__ is erro


@pytest.mark.parametrize(
    ("conta", "esperado"),
    [
        (
            {
                "id": 42,
                "username": "maria",
                "firstName": "Maria",
                "lastName": "Silva",
                "email": "maria@example.com",
                "enabled": True,
                "attributes": {"cpf": ["12345678900"], "rf": ["1234567"]},
            },
            {
                "kc_user_id": "42",
                "username": "maria",
                "nome": "Maria Silva",
                "email": "maria@example.com",
                "ativo": True,
                "cpf": "12345678900",
                "rf": "1234567",
            },
        ),
        (
            {"id": "conta-inativa"},
            {
                "kc_user_id": "conta-inativa",
                "username": "",
                "nome": "",
                "email": None,
                "ativo": False,
                "cpf": None,
                "rf": None,
            },
        ),
        (None, None),
    ],
)
@patch("apps.provedores.keycloak.obter_admin_keycloak")
def test_servico_consulta_dados_com_o_provedor_unificado(
    obter_admin: MagicMock,
    conta: dict[str, Any] | None,
    esperado: dict[str, Any] | None,
) -> None:
    """Alinha o contrato e preserva os dados e a ausência de conta."""
    obter_admin.return_value.get_users.return_value = (
        [conta] if conta is not None else []
    )
    provedor: ProvedorIdentidade = ProvedorKeycloak()

    assert consultar_dados_usuario("1234567", provedor) == esperado
    obter_admin.assert_called_once_with(max_retries=0)


@patch("apps.provedores.keycloak.obter_admin_keycloak")
def test_servico_preserva_indisponibilidade_na_consulta_de_dados(
    obter_admin: MagicMock,
) -> None:
    """Propaga a falha do adaptador pelo serviço sem expor detalhes do SDK."""
    obter_admin.return_value.get_users.side_effect = KeycloakConnectionError(
        "detalhe interno"
    )

    with pytest.raises(
        ConsultaUsuariosIndisponivelError,
        match=(
            "^Falha ao consultar dados do usuário: "
            "Provedor de identidade indisponível\\.$"
        ),
    ):
        consultar_dados_usuario("1234567", ProvedorKeycloak())
