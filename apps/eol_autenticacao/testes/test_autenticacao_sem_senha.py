"""Testes do fluxo de autenticação sem senha pela rota do Gateway."""

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, call, patch

import httpx
import pytest
from django.urls import reverse
from keycloak.exceptions import KeycloakConnectionError, KeycloakPutError
from rest_framework.test import APIClient

if TYPE_CHECKING:
    from rest_framework.response import _MonkeyPatchedResponse

_ID_KEYCLOAK = "338651b8-fc20-46f2-99e0-cffba99efa91"
_ID_CORESSO = "ff5c4b7d-a42a-4ec5-a100-6aa5e60be3ca"
_RF = "1234567"
_CPF = "01234567890"
_NOME = "Maria Silva"
_USUARIO_EOL = "/api/v1/professores/servidores/buscar-usuario-eol/"
_CONTRATOS_ATIVOS = f"/api/v1/funcionarios/{_CPF}/contratos-externos-ativos/"
_PERFIS = f"/identidade-token/api/v1/perfis/{_ID_KEYCLOAK}/"
_USUARIO_AUSENTE = "Usuário não encontrado."
_CREDENCIAIS_INVALIDAS = "Usuário ou senha incorretos."
_FALHA_TECNICA = (
    "Houve um comportamento inesperado do sistema. Por favor, contate a SME."
)
_PROJECAO_AUSENTE = {"detail": "Projeção de usuário não encontrada."}
_DADOS_EOL = {"CodigoRf": _RF, "Cpf": _CPF}
_FUNCOES_EXTERNAS_ESPERADAS = [12, 21]
_GRUPOS_FUNCOES_EXTERNAS = [
    {"id": 1, "grupo": 1, "funcao_externa_codigo": 21},
    {"id": 2, "grupo": 3, "funcao_externa_codigo": 12},
    {"id": 3, "grupo": 4, "funcao_externa_codigo": 21},
]
_GRUPOS = "https://token.test/api/v1/autorizacao-sgp/grupos-funcoes-externas/"


@pytest.fixture
def integracoes(settings: Any) -> Iterator[MagicMock]:
    """Mantém o provedor e os adaptadores reais, simulando as chamadas."""
    settings.API_KEY = "teste"
    settings.API_KEY_HEADER = "X-API-Key"
    settings.PROVEDOR_IDENTIDADE = "apps.provedores.keycloak.ProvedorKeycloak"
    settings.TOKEN_MS_URL = "https://token.test"

    dependencias = MagicMock()
    dependencias.obter_admin.return_value = dependencias.admin
    dependencias.admin.get_users.return_value = [_conta(_RF)]
    dependencias.professores.get.return_value = httpx.Response(204)
    dependencias.token.get.return_value = httpx.Response(
        200, json={"perfis": []}
    )
    clientes = {
        "professores": dependencias.professores,
        "token": dependencias.token,
    }
    with (
        patch(
            "keycloak.KeycloakAdmin",
            new=dependencias.obter_admin,
        ),
        patch(
            "apps.eol_autenticacao.services.clientes.get_api_client",
            side_effect=clientes.__getitem__,
        ),
    ):
        yield dependencias


def _conta(login: str, ativo: bool = True) -> dict:
    """Cria um cadastro com identificadores distintos em cada sistema."""
    return {
        "id": _ID_KEYCLOAK,
        "username": login,
        "firstName": "Maria",
        "lastName": "Silva",
        "enabled": ativo,
        "attributes": {"id_coresso": [_ID_CORESSO], "rf": [_RF]},
    }


def _requisitar(login: str, chave: str = "teste") -> "_MonkeyPatchedResponse":
    """Consulta a rota com os dados do cenário."""
    url = reverse(
        "eol_autenticacao:autenticar-sem-senha", kwargs={"login": login}
    )
    cliente = APIClient()
    if chave:
        cliente.credentials(HTTP_X_API_KEY=chave)
    return cliente.get(url)


@pytest.mark.parametrize(
    ("resposta_eol", "nome"),
    [
        (
            httpx.Response(
                200, json={**_DADOS_EOL, "Nome": "  Maria   de \t Souza  "}
            ),
            "Maria de Souza",
        ),
        (
            httpx.Response(200, json={**_DADOS_EOL, "Nome": " Maria  Silva "}),
            _NOME,
        ),
        (httpx.Response(200, json={**_DADOS_EOL, "Nome": "   "}), _NOME),
        (httpx.Response(200, json={**_DADOS_EOL, "Nome": None}), _NOME),
        (httpx.Response(204), _NOME),
    ],
)
def test_sincroniza_nome_e_retorna_contrato_legado(
    integracoes: MagicMock, resposta_eol: httpx.Response, nome: str
) -> None:
    """Consulta pelo login validado e retorna o UUID do CoreSSO."""
    integracoes.professores.get.return_value = resposta_eol

    resposta = _requisitar(f" {_RF} ")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "usuarioId": _ID_CORESSO,
        "codigoRf": _RF,
        "status": 0,
        "nome": nome,
    }
    integracoes.obter_admin.assert_called_once()
    assert integracoes.obter_admin.call_args.kwargs["max_retries"] == 0
    integracoes.admin.get_users.assert_called_once_with(
        query={"username": _RF, "exact": True}
    )
    integracoes.professores.get.assert_called_once_with(
        _USUARIO_EOL, params={"codigo_rf": _RF}
    )
    integracoes.token.get.assert_not_called()
    if nome == _NOME:
        integracoes.admin.update_user.assert_not_called()
    else:
        integracoes.admin.update_user.assert_called_once_with(
            user_id=_ID_KEYCLOAK,
            payload={"firstName": "Maria", "lastName": "de Souza"},
        )


@pytest.mark.parametrize("acoes", [[], ["VERIFY_EMAIL"], ["UPDATE_PASSWORD"]])
def test_conta_elegivel_retorna_ok_com_ou_sem_acoes_pendentes(
    integracoes: MagicMock, acoes: list[str]
) -> None:
    """Retorna o resultado da consulta independentemente da troca de senha."""
    conta = _conta(_RF)
    conta["requiredActions"] = acoes
    integracoes.admin.get_users.return_value = [conta]

    resposta = _requisitar(_RF)

    assert resposta.status_code == 200
    assert resposta.json()["status"] == 0


@pytest.mark.parametrize("login", [_RF, "maria.silva", "012.345.678-90"])
def test_usa_login_quando_rf_ausente(
    integracoes: MagicMock, login: str
) -> None:
    """Usa o login no nome e em codigoRf quando falta RF."""
    conta = _conta(login)
    del conta["attributes"]["rf"]
    integracoes.admin.get_users.return_value = [conta]

    resposta = _requisitar(login)

    assert resposta.status_code == 200
    assert resposta.json()["codigoRf"] == login
    if login == _RF:
        integracoes.professores.get.assert_called_once_with(
            _USUARIO_EOL, params={"codigo_rf": login}
        )
    else:
        integracoes.professores.get.assert_not_called()
    integracoes.token.get.assert_not_called()


@pytest.mark.parametrize("chave", ["", "incorreta"])
def test_exige_api_key(integracoes: MagicMock, chave: str) -> None:
    """Bloqueia a consulta antes de acessar as dependências."""
    assert _requisitar(_RF, chave).status_code == 401
    integracoes.obter_admin.assert_not_called()


@pytest.mark.parametrize("login", ["  ", "1" * 21])
def test_rejeita_login_invalido(integracoes: MagicMock, login: str) -> None:
    """Retorna erro de campo quando o login é vazio ou excede o limite."""
    resposta = _requisitar(login)

    assert resposta.status_code == 400
    assert "login" in resposta.json()
    integracoes.obter_admin.assert_not_called()


@pytest.mark.parametrize(
    ("login", "usuario", "mensagem"),
    [
        (_RF, [], _CREDENCIAIS_INVALIDAS),
        (_RF, [_conta("outro")], _CREDENCIAIS_INVALIDAS),
        (_CPF, [_conta(_CPF, ativo=False)], _USUARIO_AUSENTE),
        (_CPF, [], _USUARIO_AUSENTE),
    ],
)
def test_conta_ausente_ou_externa_desabilitada(
    integracoes: MagicMock, login: str, usuario: list[dict], mensagem: str
) -> None:
    """Restringe a consulta à conta habilitada com username correspondente."""
    integracoes.admin.get_users.return_value = usuario

    resposta = _requisitar(login)

    assert resposta.status_code == 401
    assert resposta.json() == mensagem
    integracoes.professores.get.assert_not_called()
    integracoes.token.get.assert_not_called()


def test_conta_interna_desabilitada_retorna_status_quatro(
    integracoes: MagicMock,
) -> None:
    """Devolve o resultado legado de usuário não encontrado."""
    integracoes.admin.get_users.return_value = [_conta(_RF, ativo=False)]

    resposta = _requisitar(_RF)

    assert resposta.status_code == 200
    assert resposta.json() == {
        "usuarioId": "00000000-0000-0000-0000-000000000000",
        "status": 4,
        "nome": None,
        "codigoRf": None,
    }
    integracoes.professores.get.assert_not_called()
    integracoes.token.get.assert_not_called()


@pytest.mark.parametrize(
    "id_coresso", [[], ["invalido"], ["00000000-0000-0000-0000-000000000000"]]
)
def test_exige_id_coresso_valido(
    integracoes: MagicMock, id_coresso: list[str]
) -> None:
    """Indica falha de integração quando o UUID de compatibilidade falta."""
    conta = _conta(_RF)
    conta["attributes"]["id_coresso"] = id_coresso
    integracoes.admin.get_users.return_value = [conta]

    resposta = _requisitar(_RF)
    assert resposta.status_code == 400
    assert resposta.json() == _FALHA_TECNICA
    integracoes.professores.get.assert_not_called()


@pytest.mark.parametrize(
    ("url_token", "prefixo"),
    [
        ("https://token.test", "/identidade-token/api/v1"),
        ("https://token.test/identidade-token", "/api/v1"),
    ],
)
def test_perfil_no_sgp_dispensa_consulta_de_contrato(
    settings: Any, integracoes: MagicMock, url_token: str, prefixo: str
) -> None:
    """Envia o ID nativo da conta ao Token e usa o filtro do SGP."""
    settings.TOKEN_MS_URL = url_token
    integracoes.admin.get_users.return_value = [_conta(_CPF)]
    integracoes.professores.get.return_value = httpx.Response(
        200, json={**_DADOS_EOL, "Nome": "  Maria   de Souza  "}
    )
    integracoes.token.get.return_value = httpx.Response(
        200, json={"perfis": [{"sistema_id": 1000}], "contrato_externo": True}
    )

    resposta = _requisitar(_CPF)

    assert resposta.status_code == 200
    assert resposta.json()["nome"] == "Maria de Souza"
    assert resposta.json()["codigoRf"] == _RF
    integracoes.token.get.assert_called_once_with(
        f"{prefixo}/perfis/{_ID_KEYCLOAK}/", params={"sistema_id": 1000}
    )
    integracoes.professores.get.assert_called_once_with(
        _USUARIO_EOL, params={"cpf": _CPF}
    )


@pytest.mark.parametrize(
    "projecao",
    [
        httpx.Response(400, json=_PROJECAO_AUSENTE),
        httpx.Response(200, json={"perfis": []}),
        httpx.Response(200, json={"perfis": [{"sistema_id": 42}]}),
    ],
)
def test_externo_sem_perfil_e_sem_contrato_ativo(
    integracoes: MagicMock, projecao: httpx.Response
) -> None:
    """Retorna 401 quando o candidato não tem perfil nem contrato ativo.

    Args:
        integracoes: Mocks do provedor de identidade e dos microsserviços.
        projecao: Resposta simulada da consulta de perfis no MS Token.
    """
    integracoes.admin.get_users.return_value = [_conta(_CPF)]

    integracoes.token.get.side_effect = [
        projecao,
        httpx.Response(200, json=_GRUPOS_FUNCOES_EXTERNAS),
    ]

    integracoes.professores.get.side_effect = [
        httpx.Response(
            200,
            json={
                **_DADOS_EOL,
                "Nome": "Nome Novo",
                "FuncoesExternas": [{"Codigo": 42}],
            },
        ),
        httpx.Response(200, json=[]),
    ]

    resposta = _requisitar(_CPF)

    assert resposta.status_code == 401
    assert resposta.json() == _USUARIO_AUSENTE
    integracoes.assert_has_calls(
        [
            call.professores.get(_USUARIO_EOL, params={"cpf": _CPF}),
            call.admin.update_user(
                user_id=_ID_KEYCLOAK,
                payload={"firstName": "Nome", "lastName": "Novo"},
            ),
            call.token.get(_PERFIS, params={"sistema_id": 1000}),
            call.token.get(_GRUPOS, params={}),
            call.professores.get(
                _CONTRATOS_ATIVOS,
                params={"cd_funcao_externa": _FUNCOES_EXTERNAS_ESPERADAS},
            ),
        ]
    )


@pytest.mark.parametrize("funcao", _FUNCOES_EXTERNAS_ESPERADAS)
def test_externo_sem_perfil_com_contrato_ativo(
    integracoes: MagicMock, funcao: int
) -> None:
    """Usa o CPF do login e aceita o contrato ativo de uma função elegível."""
    conta = _conta(_CPF)
    conta["attributes"]["cpf"] = ["999.999.999-99"]
    integracoes.admin.get_users.return_value = [conta]

    integracoes.token.get.side_effect = [
        httpx.Response(200, json={"perfis": []}),
        httpx.Response(200, json=_GRUPOS_FUNCOES_EXTERNAS),
    ]

    integracoes.professores.get.side_effect = [
        httpx.Response(204),
        httpx.Response(
            200,
            json=[
                {
                    "pessoa_id": 123,
                    "cpf": _CPF,
                    "nome": _NOME,
                    "ue_codigo": "000532",
                    "funcao": funcao,
                }
            ],
        ),
    ]

    resposta = _requisitar(_CPF)

    assert resposta.status_code == 200
    assert resposta.json()["usuarioId"] == _ID_CORESSO

    integracoes.assert_has_calls(
        [
            call.professores.get(_USUARIO_EOL, params={"cpf": _CPF}),
            call.token.get(_PERFIS, params={"sistema_id": 1000}),
            call.token.get(_GRUPOS, params={}),
            call.professores.get(
                _CONTRATOS_ATIVOS,
                params={"cd_funcao_externa": _FUNCOES_EXTERNAS_ESPERADAS},
            ),
        ]
    )

    assert integracoes.token.get.call_args_list == [
        call(_PERFIS, params={"sistema_id": 1000}),
        call(_GRUPOS, params={}),
    ]

    assert integracoes.professores.get.call_args_list == [
        call(_USUARIO_EOL, params={"cpf": _CPF}),
        call(
            _CONTRATOS_ATIVOS,
            params={"cd_funcao_externa": _FUNCOES_EXTERNAS_ESPERADAS},
        ),
    ]


@pytest.mark.parametrize("login", ["12345678", "123456789012"])
def test_externo_sem_perfil_com_cpf_fora_do_contrato(
    integracoes: MagicMock, login: str
) -> None:
    """Evita consultar contratos para um login fora do formato de CPF."""
    conta = _conta(login)
    conta["attributes"]["cpf"] = ["012.345.678-90"]
    integracoes.admin.get_users.return_value = [conta]

    integracoes.token.get.side_effect = [
        httpx.Response(200, json={"perfis": []}),
        httpx.Response(200, json=_GRUPOS_FUNCOES_EXTERNAS),
    ]

    resposta = _requisitar(login)

    assert resposta.status_code == 401
    assert resposta.json() == _USUARIO_AUSENTE

    assert integracoes.token.get.call_args_list == [
        call(_PERFIS, params={"sistema_id": 1000}),
        call(_GRUPOS, params={}),
    ]

    integracoes.professores.get.assert_not_called()


@pytest.mark.parametrize(
    ("etapa", "erro"),
    [
        ("keycloak", KeycloakConnectionError("interno")),
        ("atualizacao", KeycloakPutError("interno", response_code=400)),
        ("nome", httpx.Response(200, json="interno")),
        ("nome", httpx.Response(200, json={**_DADOS_EOL, "Nome": 42})),
        (
            "nome",
            httpx.Response(200, json={**_DADOS_EOL, "Cpf": "outro"}),
        ),
        ("nome", httpx.Response(404)),
        ("nome", httpx.Response(409)),
        ("nome", httpx.Response(503, text="interno")),
        ("nome", httpx.ReadTimeout("interno")),
        ("nome", RuntimeError("falha inesperada")),
        ("token", httpx.Response(400, json={"detail": "interno"})),
        ("token", httpx.Response(200, json={"perfis": None})),
        ("token", httpx.Response(200, text="interno")),
        ("token", httpx.ConnectError("interno")),
        ("contratos", httpx.Response(404)),
        ("contratos", httpx.Response(200, text="interno")),
        ("contratos", httpx.Response(200, json={"contratos": []})),
        ("contratos", httpx.Response(200, json=[None])),
        (
            "contratos",
            httpx.Response(200, json=[{"cpf": "99999999999", "funcao": 12}]),
        ),
        (
            "contratos",
            httpx.Response(200, json=[{"cpf": _CPF, "funcao": True}]),
        ),
        (
            "contratos",
            httpx.Response(200, json=[{"cpf": _CPF, "funcao": 7}]),
        ),
        ("contratos", httpx.ReadTimeout("interno")),
    ],
)
def test_falhas_de_integracao_tem_resposta_estavel(
    integracoes: MagicMock,
    etapa: str,
    erro: Exception | httpx.Response,
) -> None:
    """Retorna a mensagem legada com HTTP 400 em falhas técnicas e timeouts."""
    integracoes.admin.get_users.return_value = [_conta(_CPF)]
    if etapa == "keycloak":
        integracoes.admin.get_users.side_effect = erro
    elif etapa == "atualizacao":
        integracoes.professores.get.return_value = httpx.Response(
            200, json={**_DADOS_EOL, "Nome": "Nome Novo"}
        )
        integracoes.admin.update_user.side_effect = erro
    elif etapa == "contratos":
        integracoes.token.get.side_effect = [
            httpx.Response(200, json={"perfis": []}),
            httpx.Response(200, json=_GRUPOS_FUNCOES_EXTERNAS),
        ]
        integracoes.professores.get.side_effect = [
            httpx.Response(204),
            erro,
        ]

    else:
        consulta = (
            integracoes.token.get
            if etapa == "token"
            else integracoes.professores.get
        )
        if isinstance(erro, httpx.Response):
            consulta.return_value = erro
        else:
            consulta.side_effect = erro

    resposta = _requisitar(_CPF)

    assert resposta.status_code == 400
    assert resposta.json() == _FALHA_TECNICA
    if etapa == "atualizacao":
        integracoes.token.get.assert_not_called()

    elif etapa == "contratos":
        assert integracoes.token.get.call_args_list == [
            call(_PERFIS, params={"sistema_id": 1000}),
            call(_GRUPOS, params={}),
        ]

        assert integracoes.professores.get.call_args_list == [
            call(_USUARIO_EOL, params={"cpf": _CPF}),
            call(
                _CONTRATOS_ATIVOS,
                params={"cd_funcao_externa": _FUNCOES_EXTERNAS_ESPERADAS},
            ),
        ]


@pytest.mark.parametrize(
    ("retorno", "mensagem"),
    [
        (
            httpx.Response(200, json=[]),
            "Nenhuma função externa foi vinculada.",
        ),
        (httpx.Response(200, json={}), _FALHA_TECNICA),
        (httpx.Response(200, json=[{}]), _FALHA_TECNICA),
        (
            httpx.Response(200, json=[{"funcao_externa_codigo": True}]),
            _FALHA_TECNICA,
        ),
        (httpx.Response(200, text="inválido"), _FALHA_TECNICA),
        (httpx.Response(200, json=[None]), _FALHA_TECNICA),
        (
            httpx.Response(200, json=[{"funcao_externa_codigo": "12"}]),
            _FALHA_TECNICA,
        ),
        (httpx.Response(503), _FALHA_TECNICA),
        (httpx.ConnectError("interno"), _FALHA_TECNICA),
        (httpx.ReadTimeout("interno"), _FALHA_TECNICA),
    ],
)
def test_funcoes_externas_vazias_ou_com_falha(
    integracoes: MagicMock,
    retorno: httpx.Response | Exception,
    mensagem: str,
) -> None:
    """Não consulta contratos sem uma lista válida de funções externas.

    Args:
        integracoes: Mocks do provedor de identidade e dos microsserviços.
        retorno: Resposta ou exceção simulada na consulta das funções.
        mensagem: Mensagem de erro esperada no corpo da resposta.
    """
    integracoes.admin.get_users.return_value = [_conta(_CPF)]

    integracoes.token.get.side_effect = [
        httpx.Response(200, json={"perfis": []}),
        retorno,
    ]

    resposta = _requisitar(_CPF)

    assert resposta.status_code == 400
    assert resposta.json() == mensagem

    assert integracoes.token.get.call_args_list == [
        call(_PERFIS, params={"sistema_id": 1000}),
        call(_GRUPOS, params={}),
    ]

    integracoes.professores.get.assert_called_once_with(
        _USUARIO_EOL, params={"cpf": _CPF}
    )
