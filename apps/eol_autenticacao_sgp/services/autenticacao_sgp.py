"""Serviços dos endpoints legados de autenticação do SGP."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from string import Formatter
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from django.conf import settings

from apps.autenticacao import keycloak_admin
from apps.core.api_clients import get_api_client
from apps.core.constants import TAMANHO_SUFIXO_SENHA_PADRAO_SGP
from apps.core.utils import (
    capturar_somente_numeros_em_string,
)
from apps.eol_autenticacao.services.clientes import obter_usuario_eol
from apps.eol_autenticacao_sgp.constants import (
    MENSAGEM_USUARIO_NAO_ENCONTRADO_SGP,
    TIPO_CODIGO_REINICIAR_SENHA_SGP,
    CodigoReiniciarSenhaSGP,
)
from apps.provedores.contratos import (
    AcessoAutorizacao,
    ProvedorIdentidade,
    UsuarioIdentidade,
    UsuarioIdentidadeCompatibilidade,
)
from apps.provedores.excecoes import (
    ContaNaoEncontradaError,
    ProvedorIndisponivelError,
)
from apps.provedores.fabrica import (
    obter_provedor_autorizacao,
    obter_provedor_identidade,
)

_EMAIL_REGEX = re.compile(
    r"\A(?:"
    r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+"
    r"(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@"
    r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+"
    r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
    r")\Z",
    re.IGNORECASE,
)

_ERRO_PERMISSOES = "Não foi possível consultar as permissões do perfil."
_GRUPO_PROFESSOR_CJ = 7
_SISTEMA_SGP = 1000
_PREFIXO_TOKEN_API = "/api/v1"
_PREFIXO_TOKEN_API_LEGADO = "/identidade-token/api/v1"


def _obter_prefixo_token() -> str:
    """Retorna o prefixo da API conforme a URL configurada do MS-Token."""
    return (
        _PREFIXO_TOKEN_API
        if urlsplit(settings.TOKEN_MS_URL).path.rstrip("/")
        else _PREFIXO_TOKEN_API_LEGADO
    )


class ConsultaPermissoesPerfilError(Exception):
    """Representa uma falha de comunicação na consulta de permissões."""

    def __init__(self, status: int = 502) -> None:
        """Inicializa a falha sem expor detalhes internos do destino."""
        super().__init__(_ERRO_PERMISSOES)
        self.status = status


class ServicoPermissoesPerfil:
    """Consulta concessões e solicita sua tradução para o contrato legado."""

    def carregar(self, perfil: UUID) -> list[int]:
        """Consulta o perfil original do legado sem acessar uma conta.

        Args:
            perfil: GUID do grupo no CoreSSO.

        Returns:
            Lista de códigos ou lista vazia quando não houver permissões.

        Raises:
            ConsultaPermissoesPerfilError: Se o serviço falhar ou responder
                fora do contrato; status 504 em caso de timeout.
        """
        prefixo = _obter_prefixo_token()

        try:
            acessos = obter_provedor_autorizacao().consultar(perfil)
            if not acessos:
                return []
            resposta = get_api_client("token").post(
                f"{prefixo}/autorizacao-sgp/permissoes/traduzir/",
                payload={"acessos": acessos},
            )
        except httpx.TimeoutException as erro:
            raise ConsultaPermissoesPerfilError(504) from erro
        except httpx.HTTPError as erro:
            raise ConsultaPermissoesPerfilError from erro
        except ProvedorIndisponivelError as erro:
            raise ConsultaPermissoesPerfilError from erro
        if resposta.status_code != 200:
            raise ConsultaPermissoesPerfilError
        try:
            permissoes = resposta.json()
        except ValueError as erro:
            raise ConsultaPermissoesPerfilError from erro
        if not isinstance(permissoes, list) or any(
            not isinstance(codigo, int) or isinstance(codigo, bool)
            for codigo in permissoes
        ):
            raise ConsultaPermissoesPerfilError
        return permissoes


class ConsultaAbrangenciaError(Exception):
    """Indica uma falha na consulta à API de Abrangência."""


def _login_eh_int32(login: str) -> bool:
    """Verifica se o login pode ser convertido para Int32.

    Args:
        login: Login informado na consulta.

    Returns:
        True quando o login representa um inteiro de 32 bits.
    """
    valor = login.strip()

    if re.fullmatch(r"[+-]?\d+", valor, flags=re.ASCII) is None:
        return False

    try:
        numero = int(valor)
    except ValueError:
        return False

    return -(2**31) <= numero < 2**31


def _email_valido(email: str | None) -> bool:
    """Valida o formato do e-mail conforme a regra do Legado.

    Args:
        email: Endereço de e-mail a validar.

    Returns:
        True quando o e-mail possui formato válido.
    """
    if not isinstance(email, str) or not email.strip():
        return False

    return _EMAIL_REGEX.fullmatch(email) is not None


def _buscar_dre_vigente(login: str) -> str | None:
    """Consulta a DRE vigente de um usuário no MS-Abrangência.

    Args:
        login: Login do usuário.

    Returns:
        Código da DRE vigente ou None quando não encontrada.

    Raises:
        ConsultaAbrangenciaError: Se a integração retornar erro
            ou dados fora do contrato esperado.
    """
    url_abrangencia = f"/api/abrangencia/usuarios/{login}/dre-vigente"

    resposta = get_api_client("abrangencia").get(url_abrangencia)

    if resposta.status_code == 204:
        return None

    if resposta.status_code != 200:
        raise ConsultaAbrangenciaError(
            f"MS-Abrangência retornou HTTP {resposta.status_code}."
        )

    try:
        dados = resposta.json()
    except ValueError as exc:
        raise ConsultaAbrangenciaError(
            "MS-Abrangência retornou JSON inválido."
        ) from exc

    if not isinstance(dados, dict):
        raise ConsultaAbrangenciaError(
            "MS-Abrangência retornou dados inválidos."
        )

    if dados.get("login") != login:
        raise ConsultaAbrangenciaError(
            "MS-Abrangência retornou um login divergente."
        )

    codigo = dados.get("dreCodigo")

    if (
        isinstance(codigo, bool)
        or not isinstance(codigo, str | int)
        or not str(codigo).strip()
    ):
        raise ConsultaAbrangenciaError(
            "MS-Abrangência retornou um código de DRE inválido."
        )

    return str(codigo)


def alterar_email_usuario(login: str, email: str) -> None:
    """Altere o e-mail de um usuário existente.

    Args:
        login: Login cadastrado do usuário.
        email: Novo endereço de e-mail.

    Raises:
        ProvedorIndisponivelError: Se a operação não puder ser concluída.
    """
    provedor = obter_provedor_identidade()
    conta = provedor.buscar_usuario_por_login(login)

    if conta is None:
        return

    try:
        provedor.alterar_email(conta, email)
    except ContaNaoEncontradaError:
        return


def usuario_existe_coresso(login: str) -> bool:
    """Verifica a existência de um usuário no provedor de identidade.

    Args:
        login: Login cadastrado do usuário.

    Returns:
        True quando o usuário existir ou False quando não encontrado.

    Raises:
        ProvedorIndisponivelError: Se a consulta não puder ser concluída.
    """
    provedor = obter_provedor_identidade()
    conta = provedor.buscar_usuario_por_login(login)

    return conta is not None


@dataclass(frozen=True, slots=True)
class DadosRetornoReiniciarSenhaSGP:
    """Representa os dados de retorno do reinício de senha SGP."""

    codigo: TIPO_CODIGO_REINICIAR_SENHA_SGP
    mensagem: str | None


def prepara_senha_padrao_sgp(identificador: str) -> str:
    """Prepara a senha padrão do SGP para o usuário.

    Args:
        identificador: Identificador do login do usuário.

    Returns:
        Senha padrão formatada.
    """
    formato: str | None = settings.EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO
    if not formato:
        raise DadosAcessoSGPError("integracao")

    try:
        partes = Formatter().parse(formato)
        campos = [
            (campo, especificacao, conversao)
            for _, campo, especificacao, conversao in partes
            if campo is not None
        ]
    except ValueError as erro:
        raise DadosAcessoSGPError("integracao") from erro

    if campos != [("sufixo_login", "", None)]:
        raise DadosAcessoSGPError("integracao")

    sufixo = identificador[-TAMANHO_SUFIXO_SENHA_PADRAO_SGP:].zfill(
        TAMANHO_SUFIXO_SENHA_PADRAO_SGP
    )
    senha_padrao = formato.format(sufixo_login=sufixo)

    return senha_padrao


def reiniciar_senha_usuario(
    login: str,
) -> DadosRetornoReiniciarSenhaSGP:
    """Reinicia a senha padrão SGP de um usuário existente.

    Para contas existentes, usa o RF cadastrado ou o CPF quando ele coincide
    com o login e a conta não tem RF. Se a conta estiver ausente, tenta
    provisioná-la com os dados do EOL.

    Args:
        login: RF ou CPF usado como login. A consulta utiliza seus dígitos.

    Returns:
        Resultado com código de sucesso e o RF normalizado, ou mensagem
        nula se a consulta for por CPF. Se o cadastro estiver ausente
        no provedor e no EOL, devolve o código e a mensagem de usuário
        não encontrado.

    Raises:
        DadosAcessoSGPError: Se o login for inválido, faltarem dados no
            cadastro ou na configuração, ou houver falha ao provisionar
            a conta ou reiniciar a senha.
        ProvedorIndisponivelError: Se falhar a obtenção do provedor ou a
            busca inicial da conta.
        TempoLimiteConsultaError: Se a busca de cadastro no EOL exceder
            o tempo limite.
        ConsultaServicoError: Se a consulta ao EOL falhar ou devolver
            dados inválidos.
    """
    provedor = obter_provedor_identidade()
    identificador = capturar_somente_numeros_em_string(login)
    eh_cpf = len(identificador) == 11
    retorno = None if eh_cpf else identificador

    if not identificador:
        raise DadosAcessoSGPError("parametro_invalido")

    conta = provedor.buscar_usuario_compatibilidade(identificador)

    if conta is None:
        return obter_usuario_eol_e_cria_acesso_senha_temporaria(
            identificador, False
        )

    rf_ou_cpf = conta.rf
    if not rf_ou_cpf and eh_cpf and conta.cpf == identificador:
        rf_ou_cpf = conta.cpf

    if not rf_ou_cpf or not conta.cpf or not conta.nome:
        raise DadosAcessoSGPError("integracao")

    senha_padrao = prepara_senha_padrao_sgp(rf_ou_cpf)

    try:
        if not conta.ativo:
            provedor.ativar_usuario(conta.id)

        provedor.limpar_historico_senhas_por_usuario(conta.id)

        provedor.reiniciar_senha(conta, senha_padrao, False)

        return DadosRetornoReiniciarSenhaSGP(
            codigo=CodigoReiniciarSenhaSGP.SUCESSO, mensagem=retorno
        )
    except ContaNaoEncontradaError as erro:
        raise DadosAcessoSGPError("usuario_nao_encontrado") from erro
    except ProvedorIndisponivelError as erro:
        raise DadosAcessoSGPError("integracao") from erro


def obter_usuario_eol_e_cria_acesso_senha_temporaria(
    identificador: str,
    com_senha_temporaria: bool = True,
) -> DadosRetornoReiniciarSenhaSGP:
    """Obtém o usuário do EOL e cria a conta no Keycloak com senha temporária.

    Args:
        identificador: Login do usuário do usuário.
        com_senha_temporaria: Indica se a senha deve ser temporária.

    Returns:
        Dados de retorno com código de sucesso ou falha e mensagem.

    Raises:
        DadosAcessoSGPError: Se houver falha
            na integração com o EOL ou Keycloak.
    """
    por_cpf = len(identificador) == 11
    usuario_eol = obter_usuario_eol(identificador, por_cpf=por_cpf)

    if usuario_eol is None:
        return DadosRetornoReiniciarSenhaSGP(
            codigo=CodigoReiniciarSenhaSGP.USUARIO_NAO_ENCONTRADO,
            mensagem=MENSAGEM_USUARIO_NAO_ENCONTRADO_SGP,
        )

    if not usuario_eol.rf or not usuario_eol.cpf or not usuario_eol.nome:
        raise DadosAcessoSGPError("integracao")

    rf_ou_cpf = usuario_eol.rf if usuario_eol.rf else usuario_eol.cpf
    senha_padrao = prepara_senha_padrao_sgp(rf_ou_cpf)

    criar_usuario_senha_temporaria(
        login=usuario_eol.rf,
        senha=senha_padrao,
        nome=usuario_eol.nome,
        email=None,
        rf=usuario_eol.rf,
        cpf=usuario_eol.cpf,
        com_senha_temporaria=com_senha_temporaria,
    )

    retorno = None if por_cpf else identificador
    return DadosRetornoReiniciarSenhaSGP(
        codigo=CodigoReiniciarSenhaSGP.SUCESSO, mensagem=retorno
    )


def criar_usuario_senha_temporaria(
    login: str,
    senha: str,
    nome: str,
    email: str | None,
    rf: str,
    cpf: str,
    com_senha_temporaria: bool = True,
) -> None:
    """Cria um usuário no Keycloak com senha temporária.

    Args:
        login: Login do usuário.
        senha: Senha inicial do usuário.
        nome: Nome completo do usuário.
        email: E-mail cadastrado, quando disponível.
        rf: Registro funcional confirmado no EOL.
        cpf: CPF confirmado no EOL.
        com_senha_temporaria: Indica se a senha deve ser temporária.

    Raises:
        ProvedorIndisponivelError: Se a operação não puder ser concluída.
    """
    provedor = obter_provedor_identidade()
    try:
        provedor.criar_usuario(
            login=login,
            senha=senha,
            nome=nome,
            email=email,
            rf=rf,
            cpf=cpf,
            com_senha_temporaria=com_senha_temporaria,
        )
    except Exception as erro:
        raise DadosAcessoSGPError("integracao") from erro


def _obter_perfil_cj() -> UUID:
    """Consulta o GUID do grupo Professor CJ no MS-Token.

    Returns:
        GUID original do perfil Professor CJ.

    Raises:
        httpx.HTTPError: Se ocorrer uma falha de comunicação.
        ValueError: Se o grupo não for encontrado ou a resposta for inválida.
    """
    prefixo = _obter_prefixo_token()

    resposta = get_api_client("token").get(
        f"{prefixo}/autorizacao-sgp/grupos/",
        params={"id": _GRUPO_PROFESSOR_CJ},
    )

    if resposta.status_code != 200:
        raise ValueError("Falha na consulta do perfil Professor CJ.")

    grupos = resposta.json()

    if (
        not isinstance(grupos, list)
        or len(grupos) != 1
        or not isinstance(grupos[0], dict)
        or grupos[0].get("id") != _GRUPO_PROFESSOR_CJ
    ):
        raise ValueError("Grupo Professor CJ não identificado.")

    guid_perfil = grupos[0].get("guid_perfil")

    if not isinstance(guid_perfil, str):
        raise ValueError("GUID do perfil inválido.")

    perfil = UUID(guid_perfil)

    if not perfil.int:
        raise ValueError("GUID do perfil zerado.")

    return perfil


def atribuir_perfil_cj(usuario_id: UUID) -> None:
    """Atribui o perfil Professor CJ à conta identificada pelo CoreSSO.

    Args:
        usuario_id: Identificador original do usuário no CoreSSO.

    Raises:
        ContaNaoEncontradaError: Se a conta não existir no provedor.
        ProvedorIndisponivelError: Se a consulta ou atribuição falhar.
        httpx.HTTPError: Se ocorrer uma falha na consulta ao MS-Token.
        ValueError: Se o perfil Professor CJ não for identificado.
    """
    conta_id = obter_provedor_identidade().obter_id_por_coresso(usuario_id)

    if conta_id is None:
        raise ContaNaoEncontradaError

    perfil = _obter_perfil_cj()

    obter_provedor_autorizacao().atribuir_perfil(
        usuario_id=conta_id,
        perfil=perfil,
        sistema=_SISTEMA_SGP,
    )


def remover_perfil_cj(usuario_id: UUID) -> None:
    """Remove o perfil Professor CJ da conta identificada pelo CoreSSO.

    Args:
        usuario_id: Identificador original do usuário no CoreSSO.

    Raises:
        ProvedorIndisponivelError: Se a consulta ou remoção falhar.
        httpx.HTTPError: Se ocorrer uma falha na consulta ao MS-Token.
        ValueError: Se o perfil Professor CJ não for identificado.
    """
    if not usuario_id.int:
        return

    conta_id = obter_provedor_identidade().obter_id_por_coresso(usuario_id)

    if conta_id is None:
        return

    perfil = _obter_perfil_cj()

    obter_provedor_autorizacao().remover_perfil(
        usuario_id=conta_id,
        perfil=perfil,
        sistema=_SISTEMA_SGP,
    )


class ServicoDadosUsuario:
    """Consulta os dados cadastrais e a DRE vigente de um usuário."""

    def carregar(self, login: str) -> dict | None:
        """Obtém os dados do Keycloak ou consulta a DRE vigente.

        Args:
            login: Login do usuário.

        Returns:
            Dados cadastrais do usuário ativo, dados da DRE vigente
            ou None quando nenhuma informação é encontrada.
        """
        usuario = keycloak_admin.obter_dados_usuario(login)

        if usuario is not None and usuario.get("ativo") is True:
            email = usuario.get("email")
            email_valido = _email_valido(email)

            return {
                "cpf": usuario.get("cpf"),
                "nome": usuario.get("nome"),
                "codigoRf": (login if _login_eh_int32(login) else None),
                "email": email if email_valido else None,
                "dreCodigo": None,
                "emailValido": email_valido,
            }

        dre_codigo = _buscar_dre_vigente(login)

        if dre_codigo is None:
            return None

        return {
            "cpf": None,
            "nome": None,
            "codigoRf": None,
            "email": None,
            "dreCodigo": dre_codigo,
            "emailValido": False,
        }


class DadosAcessoSGPError(Exception):
    """Indica uma falha na obtenção dos dados de acesso do SGP."""


@dataclass(frozen=True, slots=True)
class DadosAcessoSGP:
    """Representa os dados de acesso emitidos pelo MS-Token."""

    token: str
    data_expiracao_token: datetime
    permissoes: list[int]


class ServicoDadosAcessoSGP:
    """Consulta a identidade e solicita a emissão do JWT legado do SGP."""

    @staticmethod
    def _buscar_conta(
        provedor: ProvedorIdentidade,
        login: str,
    ) -> UsuarioIdentidadeCompatibilidade:
        """Consulta uma conta habilitada pelo login informado.

        Args:
            provedor: Provedor responsável pela consulta de identidade.
            login: Login cadastrado da conta.

        Returns:
            Conta encontrada e habilitada.

        Raises:
            DadosAcessoSGPError: Se a conta estiver ausente ou inativa.
            ProvedorIndisponivelError: Se a consulta ao provedor falhar.
        """
        conta = provedor.buscar_usuario_compatibilidade(login)

        if conta is None or not conta.ativo:
            raise DadosAcessoSGPError("usuario_nao_encontrado")

        return conta

    @classmethod
    def _resolver_dados_administrador(
        cls,
        provedor: ProvedorIdentidade,
        login_adm: str | None,
        nome_adm: str | None,
    ) -> tuple[str | None, str | None]:
        """Resolve a identificação administrativa conforme o legado.

        Consulta o administrador somente quando seu login for
        informado e seu nome estiver ausente.

        Args:
            provedor: Provedor responsável pela consulta de identidade.
            login_adm: Login opcional do administrador de suporte.
            nome_adm: Nome opcional do administrador de suporte.

        Returns:
            Login e nome administrativos ou valores nulos quando
            não houver identificação administrativa.

        Raises:
            DadosAcessoSGPError: Se o administrador precisar ser
                consultado e estiver ausente ou inativo.
            ProvedorIndisponivelError: Se a consulta ao provedor falhar.
        """
        if not login_adm:
            return None, None

        if not nome_adm:
            administrador = cls._buscar_conta(provedor, login_adm)
            nome_adm = administrador.nome

        return login_adm, nome_adm

    @staticmethod
    def _emitir_token(
        *,
        login: str,
        conta: UsuarioIdentidade,
        perfil: UUID,
        acessos: list[AcessoAutorizacao],
        login_adm: str | None,
        nome_adm: str | None,
    ) -> DadosAcessoSGP:
        """Solicita os dados de acesso ao MS-Token.

        Utiliza o login cadastrado da conta na claim rf, conforme
        a origem de CodigoRf na consulta do CoreSSO legado.

        Args:
            login: Login recebido na requisição.
            conta: Conta consultada no provedor de identidade.
            perfil: UUID do perfil solicitado.
            acessos: Recursos e ações concedidas ao perfil.
            login_adm: Login administrativo resolvido.
            nome_adm: Nome administrativo resolvido.

        Returns:
            JWT assinado, expiração e códigos de permissão.

        Raises:
            DadosAcessoSGPError: Se a comunicação falhar, a emissão
                for recusada ou a resposta estiver fora do contrato.
        """
        prefixo = _obter_prefixo_token()

        try:
            resposta = get_api_client("token").post(
                f"{prefixo}/token/sgp/",
                payload={
                    "id_conta": conta.id,
                    "login": login,
                    "nome": conta.nome,
                    "rf": conta.login,
                    "perfil": str(perfil),
                    "acessos": acessos,
                    "login_adm": login_adm,
                    "nome_adm": nome_adm,
                },
                tentativa_unica=True,
            )
        except httpx.TimeoutException as erro:
            raise DadosAcessoSGPError("timeout") from erro
        except (httpx.HTTPError, httpx.InvalidURL) as erro:
            raise DadosAcessoSGPError("integracao") from erro

        if resposta.status_code != 200:
            raise DadosAcessoSGPError("emissao_recusada")

        try:
            dados = resposta.json()

            if not isinstance(dados, dict):
                raise DadosAcessoSGPError("resposta_invalida")

            token = dados["token"]
            permissoes = dados["permissoes"]
            expiracao = datetime.fromisoformat(dados["dataExpiracaoToken"])
        except (ValueError, TypeError, KeyError) as erro:
            raise DadosAcessoSGPError("resposta_invalida") from erro

        if (
            not isinstance(token, str)
            or not token.strip()
            or expiracao.utcoffset() is None
            or not isinstance(permissoes, list)
            or any(
                not isinstance(codigo, int) or isinstance(codigo, bool)
                for codigo in permissoes
            )
        ):
            raise DadosAcessoSGPError("resposta_invalida")

        return DadosAcessoSGP(token, expiracao, permissoes)

    def carregar(
        self,
        login: str,
        perfil: UUID,
        login_adm: str | None = None,
        nome_adm: str | None = None,
    ) -> DadosAcessoSGP:
        """Carrega os dados de acesso conforme o fluxo legado do SGP.

        Args:
            login: Login do usuário principal.
            perfil: GUID do perfil solicitado.
            login_adm: Login opcional do administrador de suporte.
            nome_adm: Nome opcional do administrador de suporte.

        Returns:
            Dados de acesso emitidos pelo MS-Token.

        Raises:
            DadosAcessoSGPError: Se uma conta não for elegível,
                uma integração falhar ou a emissão for recusada.
        """
        try:
            provedor = obter_provedor_identidade()
            conta = self._buscar_conta(provedor, login)

            login_adm, nome_adm = self._resolver_dados_administrador(
                provedor,
                login_adm,
                nome_adm,
            )

            acessos = obter_provedor_autorizacao().consultar(perfil)

            return self._emitir_token(
                login=login,
                conta=conta,
                perfil=perfil,
                acessos=acessos,
                login_adm=login_adm,
                nome_adm=nome_adm,
            )
        except ProvedorIndisponivelError as erro:
            raise DadosAcessoSGPError("integracao") from erro
