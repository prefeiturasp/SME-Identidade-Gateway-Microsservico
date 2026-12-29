"""Testes de contrato e provisionamento do resumo SGP."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from apps.eol_autenticacao_sgp.services import (
    autenticacao_sgp,
    consulta_usuario_sgp,
)
from apps.provedores.contratos import UsuarioIdentidadeCompatibilidade
from apps.provedores.excecoes import (
    ContaJaExisteError,
    ProvedorIndisponivelError,
    TempoLimiteProvedorError,
)

_RF = "0012345"
_CPF = "00123456789"
_UUID = "aaaaaaaa-0000-0000-0000-000000000001"
_ROTA = "eol-autenticacao-sgp-obter-resumo"
_URL_RF = "/api/v1/professores/servidores/resumo/"
_URL_CPF = "/api/v1/funcionarios/resumo/"
_ERRO = (
    "Houve um comportamento inesperado do sistema. Por favor, contate a SME."
)
_CONTA = UsuarioIdentidadeCompatibilidade(
    id="conta-1",
    id_coresso=_UUID,
    login=_RF,
    nome="Maria Silva",
    email=None,
    ativo=True,
    rf=_RF,
    cpf=_CPF,
)
_VINCULO = {"Rf": _RF, "Cpf": _CPF, "Nome": "Maria Silva", "TipoEscola": 1}


@pytest.fixture
def integracoes(
    settings: Any,
) -> Iterator[tuple[APIClient, MagicMock, MagicMock]]:
    """Isola o HTTP do MS Professores e o provedor usados pelas views."""
    settings.API_KEY = "chave-teste"
    settings.API_KEY_HEADER = "X-API-Key"
    settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO = "Padrao{sufixo_login}"
    api = APIClient()
    api.credentials(HTTP_X_API_KEY="chave-teste")

    with (
        patch.object(
            consulta_usuario_sgp, "obter_provedor_identidade"
        ) as obter,
        patch("apps.core.api_clients.get_api_client") as cliente,
        patch.object(autenticacao_sgp, "obter_provedor_identidade", obter),
    ):
        provedor = obter.return_value
        provedor.buscar_usuario_compatibilidade.return_value = None
        professores = cliente.return_value
        professores.get.return_value = httpx.Response(200, json=[])
        yield api, provedor, professores


def _url(login: str = _RF) -> str:
    return str(reverse(_ROTA, kwargs={"login": login}))


@pytest.mark.parametrize("ativo", [True, False])
def test_resumo_da_conta_existente(integracoes: tuple, ativo: bool) -> None:
    """Retorna o UUID de compatibilidade e o login cadastrado da conta."""
    api, provedor, professores = integracoes
    provedor.buscar_usuario_compatibilidade.return_value = replace(
        _CONTA, login="Usuario", ativo=ativo, cpf=None
    )

    resposta = api.get(_url("usuario"))

    assert resposta.status_code == 200
    assert resposta.json() == {
        "id": _UUID,
        "nome": "Maria Silva",
        "numeroDocumento": None,
        "login": "Usuario",
    }
    provedor.buscar_usuario_compatibilidade.assert_called_once_with(
        login="usuario"
    )
    professores.get.assert_not_called()
    provedor.criar_usuario.assert_not_called()


@pytest.mark.parametrize("tipo_escola", [0, None, 33])
def test_cria_por_rf_e_reaproveita_a_conta(
    integracoes: tuple, tipo_escola: int | None
) -> None:
    """Usa os dados do vínculo na criação e reaproveita a conta depois."""
    api, provedor, professores = integracoes
    professores.get.return_value = httpx.Response(
        200,
        json=[
            {**_VINCULO, "TipoEscola": 999, "Nome": "Outro nome"},
            {**_VINCULO, "TipoEscola": tipo_escola},
        ],
    )
    provedor.buscar_usuario_compatibilidade.side_effect = [None, _CONTA]
    provedor.criar_usuario.return_value = replace(
        _CONTA, nome="Nome no provedor", cpf=None, login="login-provedor"
    )

    primeira = api.get(_url())
    segunda = api.get(_url())

    assert primeira.status_code == segunda.status_code == 200
    assert primeira.json() == {
        "id": _UUID,
        "nome": "Maria Silva",
        "numeroDocumento": _CPF,
        "login": _RF,
    }
    assert primeira.json() == segunda.json()
    professores.get.assert_called_once_with(_URL_RF, params={"codigo_rf": _RF})
    provedor.criar_usuario.assert_called_once_with(
        login=_RF, senha=None, nome="Maria Silva", email=None, rf=_RF, cpf=_CPF
    )


def test_cria_por_cpf_e_reinicia_senha(integracoes: tuple) -> None:
    """Usa o resumo de contratos e permite reiniciar a senha sem RF."""
    api, provedor, professores = integracoes
    externa = replace(_CONTA, login=_CPF, rf=None)
    provedor.buscar_usuario_compatibilidade.side_effect = [None, externa]
    provedor.criar_usuario.return_value = externa
    professores.get.return_value = httpx.Response(
        200,
        json=[
            {
                **_VINCULO,
                "Rf": None,
                "Cpf": " 001.234.567-89 ",
                "TipoEscola": 17,
            }
        ],
    )

    resposta = api.get(_url(_CPF))
    reinicio = api.post(
        reverse("eol-autenticacao-sgp-reiniciar-senha"),
        {"login": _CPF},
        format="multipart",
    )

    assert resposta.status_code == 200
    assert resposta.json()["login"] == _CPF
    assert resposta.json()["numeroDocumento"] == _CPF
    assert reinicio.status_code == 200
    assert reinicio.json() == {"codigoRf": None}
    professores.get.assert_called_once_with(_URL_CPF, params={"cpf": _CPF})
    provedor.criar_usuario.assert_called_once_with(
        login=_CPF,
        senha=None,
        nome="Maria Silva",
        email=None,
        rf=None,
        cpf=_CPF,
    )
    provedor.reiniciar_senha.assert_called_once_with(
        externa, "Padrao6789", False
    )


def test_prioriza_emei_quando_primeiro_vinculo_nao_tem_cpf(
    integracoes: tuple,
) -> None:
    """Aplica o fallback de tipo de escola antes da criação."""
    api, provedor, professores = integracoes
    professores.get.return_value = httpx.Response(
        200,
        json=[
            {**_VINCULO, "Cpf": None},
            {**_VINCULO, "TipoEscola": 3, "Nome": "Outro nome"},
            {**_VINCULO, "TipoEscola": 2},
        ],
    )
    provedor.criar_usuario.return_value = _CONTA

    assert api.get(_url()).status_code == 200
    assert provedor.criar_usuario.call_args.kwargs["nome"] == _CONTA.nome


@pytest.mark.parametrize(
    "vinculos",
    [[], [{**_VINCULO, "TipoEscola": 999}], [{**_VINCULO, "Cpf": " "}]],
)
def test_resumo_ausente(integracoes: tuple, vinculos: list[dict]) -> None:
    """Responde 204 sem provisionar se faltar vínculo elegível com CPF."""
    api, provedor, professores = integracoes
    professores.get.return_value = httpx.Response(200, json=vinculos)

    resposta = api.get(_url())

    assert resposta.status_code == 204
    assert resposta.content == b""
    provedor.criar_usuario.assert_not_called()


def test_retorna_erro_geral_apos_conflito_de_criacao(
    integracoes: tuple,
) -> None:
    """Traduz o conflito de criação em um erro geral de integração."""
    api, provedor, professores = integracoes
    professores.get.return_value = httpx.Response(200, json=[_VINCULO])
    provedor.criar_usuario.side_effect = ContaJaExisteError

    resposta = api.get(_url())

    assert resposta.status_code == 400
    assert resposta.json() == _ERRO
    provedor.buscar_usuario_compatibilidade.assert_called_once_with(login=_RF)
    provedor.criar_usuario.assert_called_once()


@pytest.mark.parametrize(
    "retorno",
    [
        httpx.Response(502),
        httpx.Response(200, text="invalid"),
        httpx.Response(200, json={}),
        httpx.Response(200, json=[{**_VINCULO, "Rf": "12345"}]),
        httpx.Response(200, json=[{**_VINCULO, "TipoEscola": False}]),
        pytest.param(
            httpx.Response(
                200, json=[{**_VINCULO, "Cpf": "\uff10" + _CPF[1:]}]
            ),
            id="cpf-com-digito-unicode",
        ),
        httpx.Response(
            200, json=[_VINCULO, {**_VINCULO, "Cpf": "01234567899"}]
        ),
        httpx.ReadTimeout("timeout"),
    ],
)
def test_resposta_invalida_do_ms_professores(
    integracoes: tuple, retorno: httpx.Response | Exception
) -> None:
    """Preserva o erro legado e evita gravação com dados inconsistentes."""
    api, provedor, professores = integracoes
    if isinstance(retorno, Exception):
        professores.get.side_effect = retorno
    else:
        professores.get.return_value = retorno

    resposta = api.get(_url())

    assert resposta.status_code == 400
    assert resposta.json() == _ERRO
    provedor.criar_usuario.assert_not_called()


@pytest.mark.parametrize(
    "falha", [ProvedorIndisponivelError, TempoLimiteProvedorError]
)
def test_falha_do_provedor_na_busca(
    integracoes: tuple, falha: type[Exception]
) -> None:
    """Interrompe a consulta quando a ausência da conta não é confirmada."""
    api, provedor, professores = integracoes
    provedor.buscar_usuario_compatibilidade.side_effect = falha

    resposta = api.get(_url())

    assert resposta.status_code == 400
    assert resposta.json() == _ERRO
    professores.get.assert_not_called()
    provedor.criar_usuario.assert_not_called()


@pytest.mark.parametrize(
    ("login", "caminho", "parametro", "resposta_ms", "status_esperado"),
    [
        ("ALFA123", _URL_RF, "codigo_rf", httpx.Response(200, json=[]), 204),
        ("12345678", _URL_CPF, "cpf", httpx.Response(400), 400),
    ],
)
def test_classifica_login_como_no_legado(
    integracoes: tuple,
    login: str,
    caminho: str,
    parametro: str,
    resposta_ms: httpx.Response,
    status_esperado: int,
) -> None:
    """Encaminha o login à consulta funcional escolhida pela regra legada."""
    api, provedor, professores = integracoes
    professores.get.return_value = resposta_ms

    resposta = api.get(_url(login))

    assert resposta.status_code == status_esperado
    if status_esperado == 400:
        assert resposta.json() == _ERRO
    professores.get.assert_called_once_with(caminho, params={parametro: login})
    provedor.criar_usuario.assert_not_called()


def test_conta_sem_id_coresso(integracoes: tuple) -> None:
    """Sinaliza a falha quando a conta não tem UUID de compatibilidade."""
    api, provedor, professores = integracoes
    provedor.buscar_usuario_compatibilidade.return_value = replace(
        _CONTA, id_coresso=None
    )

    resposta = api.get(_url())

    assert resposta.status_code == 400
    assert resposta.json() == _ERRO
    professores.get.assert_not_called()
    provedor.criar_usuario.assert_not_called()


def test_resumo_requer_api_key(integracoes: tuple) -> None:
    """Exige uma chave de integração válida antes das consultas."""
    api, provedor, _ = integracoes
    assert APIClient().get(_url()).status_code == 401
    api.credentials(HTTP_X_API_KEY="incorreta")
    assert api.get(_url()).status_code == 401
    provedor.buscar_usuario_compatibilidade.assert_not_called()


def test_schema_de_resumo() -> None:
    """Descreve o parâmetro de rota, a resposta e a autenticação."""
    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert schema is not None
    url = _url().replace(_RF, "{login}")
    operacao = schema["paths"][url]["get"]

    assert operacao["parameters"][0]["name"] == "login"
    assert operacao["parameters"][0]["in"] == "path"
    assert "requestBody" not in operacao
    assert set(operacao["responses"]) == {"200", "204", "400", "401"}
    assert operacao["security"]
    componente = schema["components"]["schemas"]["ObterResumoResponse"]
    assert set(componente["properties"]) == {
        "id",
        "nome",
        "numeroDocumento",
        "login",
    }
