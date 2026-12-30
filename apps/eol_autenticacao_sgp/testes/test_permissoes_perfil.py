"""Contrato e integração da consulta de permissões por perfil legado."""

from unittest.mock import Mock, patch
from uuid import UUID

import httpx
from django.test import SimpleTestCase, override_settings
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from apps.eol_autenticacao_sgp.services.autenticacao_sgp import (
    ConsultaPermissoesPerfilError,
    ServicoPermissoesPerfil,
)
from apps.provedores.excecoes import ProvedorIndisponivelError

PERFIL = UUID("aaaaaaaa-0000-0000-0000-000000000001")
BASE = "/identidade-gateway/api/v1/eol-autenticacao-sgp/"
URL = f"{BASE}CarregarPermissoesPorPerfil/{PERFIL}"
CLIENTE = "apps.eol_autenticacao_sgp.services.autenticacao_sgp.get_api_client"
ACESSOS = [
    {
        "recurso": {
            "id": "recurso-10",
            "atributos": {
                "coresso_sis_id": ["1000"],
                "coresso_mod_id": ["10"],
                "modulo_raiz": ["true"],
            },
        },
        "acoes": ["consultar"],
    }
]


@override_settings(API_KEY="teste", TOKEN_MS_URL="http://token:8000")
class TestPermissoesPerfil(SimpleTestCase):
    """Preserva o contrato consultando um perfil por vez."""

    def setUp(self) -> None:
        """Prepara o cliente autenticado do Gateway."""
        self.provedor = Mock()
        self.provedor.consultar.return_value = ACESSOS
        substituto = patch(
            "apps.eol_autenticacao_sgp.services.autenticacao_sgp.obter_provedor_autorizacao",
            return_value=self.provedor,
        )
        substituto.start()
        self.addCleanup(substituto.stop)
        self.cliente = APIClient()
        self.cliente.credentials(HTTP_X_API_KEY="teste")

    def test_retorno_legado_e_prefixos_do_destino(self) -> None:
        """Retorna a lista JSON sem envelope, para ambas as URLs base."""
        for base, prefixo in [
            ("http://token:8000", "/identidade-token/api/v1"),
            ("http://token:8000/identidade-token/", "/api/v1"),
        ]:
            with (
                self.subTest(base=base),
                override_settings(TOKEN_MS_URL=base),
                patch(CLIENTE) as fabrica,
            ):
                fabrica.return_value.post.return_value = httpx.Response(
                    200, json=[10, 12]
                )
                resposta = self.cliente.get(URL)
                assert resposta.status_code == 200
                assert resposta.json() == [10, 12]
                fabrica.assert_called_once_with("token")
                fabrica.return_value.post.assert_called_once_with(
                    f"{prefixo}/autorizacao-sgp/permissoes/traduzir/",
                    payload={"acessos": ACESSOS},
                )

    def test_sem_permissoes_retorna_204(self) -> None:
        """Preserva a resposta sem corpo para um perfil sem acessos."""
        for resposta_destino in [
            httpx.Response(200, json=[]),
        ]:
            with (
                self.subTest(status=resposta_destino.status_code),
                patch(CLIENTE) as fabrica,
            ):
                fabrica.return_value.post.return_value = resposta_destino
                resposta = self.cliente.get(URL)
                assert resposta.status_code == 204 and resposta.content == b""

    def test_uuid_invalido_nao_consulta_destino(self) -> None:
        """Rejeita o GUID malformado antes de chamar o MS-Token."""
        with patch(CLIENTE) as fabrica:
            resposta = self.cliente.get(
                BASE + "CarregarPermissoesPorPerfil/invalido"
            )
        assert resposta.status_code == 400
        fabrica.assert_not_called()

    def test_sem_concessoes_nao_chama_ms_token(self) -> None:
        """Retorna 204 quando o provedor não encontra acessos do perfil."""
        self.provedor.consultar.return_value = []
        with patch(CLIENTE) as fabrica:
            resposta = self.cliente.get(URL)
        assert resposta.status_code == 204
        fabrica.assert_not_called()
        self.provedor.consultar.assert_called_once_with(PERFIL)

    def test_indisponibilidade_do_provedor(self) -> None:
        """Retorna erro neutro sem tentar traduzir uma consulta incompleta."""
        self.provedor.consultar.side_effect = ProvedorIndisponivelError()
        with (
            patch(CLIENTE) as fabrica,
            patch("apps.core.diagnostico.logger") as log,
        ):
            resposta = self.cliente.get(URL)
        assert resposta.status_code == 502
        assert (
            log.error.call_args.kwargs["operacao"] == "permissoes_perfil_sgp"
        )
        fabrica.assert_not_called()

    def test_chave_ausente_ou_invalida(self) -> None:
        """Mantém a autenticação padrão dos endpoints do Gateway."""
        with patch(CLIENTE) as fabrica:
            assert APIClient().get(URL).status_code == 401
            assert (
                APIClient().get(URL, HTTP_X_API_KEY="errada").status_code
                == 401
            )
        fabrica.assert_not_called()

    def test_falhas_nao_sao_interpretadas_como_perfil_vazio(self) -> None:
        """Retorna erro para falha de transporte, HTTP ou conteúdo inválido."""
        casos = [
            (httpx.ConnectError("interno"), 502),
            (httpx.ReadTimeout("interno"), 504),
            (httpx.Response(400), 502),
            (httpx.Response(401), 502),
            (httpx.Response(500), 502),
            (httpx.Response(200, text="invalido"), 502),
            (httpx.Response(200, json={"permissoes": [1]}), 502),
            (httpx.Response(200, json=[True]), 502),
            (httpx.Response(200, json=["10"]), 502),
        ]
        for resultado, status in casos:
            with self.subTest(resultado=resultado), patch(CLIENTE) as fabrica:
                if isinstance(resultado, Exception):
                    fabrica.return_value.post.side_effect = resultado
                else:
                    fabrica.return_value.post.return_value = resultado
                resposta = self.cliente.get(URL)
                assert resposta.status_code == status
                assert resposta.json() == {
                    "erro": (
                        "Não foi possível consultar as permissões do perfil."
                    )
                }

    def test_servico_expoe_erro_neutro(self) -> None:
        """Não propaga mensagens internas do serviço de destino."""
        with patch(CLIENTE) as fabrica:
            fabrica.return_value.post.return_value = httpx.Response(404)
            with self.assertRaises(ConsultaPermissoesPerfilError) as contexto:
                ServicoPermissoesPerfil().carregar(PERFIL)
        assert contexto.exception.status == 502

    def test_schema_preserva_rotas_anteriores(self) -> None:
        """Publica a lista de inteiros junto dos endpoints SGP existentes."""
        schema = SchemaGenerator().get_schema(request=None, public=True)
        assert schema is not None
        paths = schema["paths"]
        resposta = paths[BASE + "CarregarPermissoesPorPerfil/{perfil}"]["get"][
            "responses"
        ]["200"]
        assert resposta["content"]["application/json"]["schema"] == {
            "type": "array",
            "items": {"type": "integer"},
        }
        assert BASE + "{login}/ValidarEmailExistente/{email}" in paths
