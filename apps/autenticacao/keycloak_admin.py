"""Cliente Keycloak Admin para gestão de credenciais.

Reaproveita o mesmo padrão de conexão do SME-Identidade-ETL
(``apps/controle_etl/orquestrador_kc.py:obter_admin_keycloak``),
mantendo um único jeito de instanciar ``KeycloakAdmin`` na
plataforma SME-Identidade.

As operações nativas deste módulo usam ``send_update_account``,
``set_user_password`` e os demais recursos do Keycloak.

O fluxo de recuperação compatível com o legado reutiliza este cliente
pelo adaptador ``apps.provedores.keycloak``. Nesse fluxo, os códigos
de recuperação e o envio de e-mail são gerenciados pelo MS-Token.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from django.conf import settings
from jwcrypto.jwt import JWTExpired
from keycloak import KeycloakOpenID
from keycloak.exceptions import (
    KeycloakAuthenticationError,
    KeycloakError,
    KeycloakPostError,
)

ERRO_USUARIO_NAO_ENCONTRADO = "usuário não encontrado"
_TOKEN_TYPE_BEARER = "Bearer"


def obter_admin_keycloak(*, max_retries: int = 1) -> Any:
    """Inicializa o cliente administrativo do Keycloak.

    Utiliza uma Service Account dedicada ao Gateway, autenticada
    via client_credentials no realm configurado. As operações
    administrativas são autorizadas conforme as permissões
    atribuídas à conta de serviço.

    Args:
        max_retries: Número máximo de tentativas adicionais
            nas requisições HTTP ao Keycloak.

    Returns:
        Instância de KeycloakAdmin configurada para autenticação
        administrativa via M2M.
    """
    from keycloak import KeycloakAdmin

    return KeycloakAdmin(
        server_url=settings.KEYCLOAK_URL_SERVIDOR,
        client_id=settings.KEYCLOAK_GATEWAY_CLIENT_ID,
        client_secret_key=settings.KEYCLOAK_GATEWAY_CLIENT_SECRET,
        grant_type="client_credentials",
        realm_name=settings.KEYCLOAK_REALM,
        user_realm_name=settings.KEYCLOAK_REALM,
        verify=settings.KEYCLOAK_VERIFICAR_SSL,
        max_retries=max_retries,
    )


def obter_openid_keycloak() -> KeycloakOpenID:
    """Inicializa o cliente OpenID Connect do Gateway.

    Utiliza um client confidencial dedicado à autenticação dos
    usuários finais via password grant, à emissão de tokens
    e ao encerramento de sessões no realm configurado.

    Returns:
        Instância de KeycloakOpenID configurada para autenticação
        e gerenciamento de sessões dos usuários.
    """
    from keycloak import KeycloakOpenID

    return KeycloakOpenID(
        server_url=settings.KEYCLOAK_URL_SERVIDOR,
        client_id=settings.KEYCLOAK_GATEWAY_OIDC_CLIENT_ID,
        client_secret_key=settings.KEYCLOAK_GATEWAY_OIDC_CLIENT_SECRET,
        realm_name=settings.KEYCLOAK_REALM,
        verify=settings.KEYCLOAK_VERIFICAR_SSL,
    )


def _resolver_user_id(admin: Any, login: str) -> str:
    """Resolve o ``user_id`` do Keycloak a partir do login informado.

    Usa ``buscar_usuario_por_login`` (RF/CPF/e-mail/username) em vez
    de ``admin.get_user_id`` (só busca por username exato e retorna
    ``None``, sem lançar exceção, quando não encontra — o que faria
    as rotas de credencial chamarem o Keycloak com ``user_id=None``
    em vez de responder 404).

    Args:
        admin: Cliente KeycloakAdmin autenticado.
        login: RF, CPF, e-mail ou username do usuário.

    Returns:
        O ``id`` do usuário no Keycloak.

    Raises:
        KeycloakGetError: Se o usuário não existir no realm.
    """
    from keycloak.exceptions import KeycloakGetError

    conta = buscar_usuario_por_login(admin, login)
    if not conta:
        raise KeycloakGetError(ERRO_USUARIO_NAO_ENCONTRADO)
    return str(conta["id"])


def disparar_redefinicao_senha(login: str) -> None:
    """Dispara o e-mail nativo do Keycloak para redefinição de senha.

    Usa a required action ``UPDATE_PASSWORD`` via
    ``send_update_account``, que envia um e-mail com link assinado
    pelo próprio Keycloak — nenhum token de recuperação é gerado ou
    validado por este serviço.

    Args:
        login: RF, CPF ou username do usuário no Keycloak.

    Raises:
        KeycloakGetError: Se o usuário não existir no realm.
    """
    admin = obter_admin_keycloak()
    user_id = _resolver_user_id(admin, login)
    admin.send_update_account(
        user_id=user_id,
        payload=["UPDATE_PASSWORD"],
        client_id=settings.KEYCLOAK_GATEWAY_OIDC_CLIENT_ID,
    )


def disparar_verificacao_email(login: str) -> None:
    """Dispara o e-mail nativo do Keycloak para verificação de e-mail.

    Usa ``send_verify_email`` — o Keycloak envia o link de
    confirmação; este serviço não manipula o token de verificação.

    Args:
        login: RF, CPF ou username do usuário no Keycloak.

    Raises:
        KeycloakGetError: Se o usuário não existir no realm.
    """
    admin = obter_admin_keycloak()
    user_id = _resolver_user_id(admin, login)
    admin.send_verify_email(
        user_id=user_id,
        client_id=settings.KEYCLOAK_GATEWAY_OIDC_CLIENT_ID,
    )


def alterar_email(login: str, novo_email: str) -> dict[str, Any]:
    """Atualiza o e-mail do usuário e reabre a verificação.

    O Keycloak marca o novo e-mail como não verificado
    automaticamente ao atualizar o atributo; disparamos o envio do
    e-mail de verificação em seguida. As duas operações não são
    atômicas no Keycloak — se ``send_verify_email`` falhar depois de
    ``update_user`` já ter sido aplicado (ex.: instabilidade do
    servidor), o e-mail já mudou de fato. Por isso a falha na
    verificação é capturada separadamente em vez de propagar: quem
    chama precisa saber que a troca ocorreu mesmo que a notificação
    não tenha saído, em vez de receber um erro genérico que sugere
    que nada foi aplicado.

    Args:
        login: RF, CPF ou username do usuário no Keycloak.
        novo_email: Novo endereço de e-mail a ser associado.

    Returns:
        Dict com ``email_alterado`` (sempre ``True`` se não lançar) e
        ``verificacao_enviada`` (``False`` se ``send_verify_email``
        falhar após o e-mail já ter sido trocado).

    Raises:
        KeycloakGetError: Se o usuário não existir no realm.
        KeycloakError: Se a própria troca de e-mail (``update_user``)
            falhar — nesse caso nada foi aplicado.
    """
    admin = obter_admin_keycloak()
    user_id = _resolver_user_id(admin, login)
    admin.update_user(user_id=user_id, payload={"email": novo_email})

    try:
        admin.send_verify_email(
            user_id=user_id,
            client_id=settings.KEYCLOAK_GATEWAY_OIDC_CLIENT_ID,
        )
    except Exception:
        return {"email_alterado": True, "verificacao_enviada": False}

    return {"email_alterado": True, "verificacao_enviada": True}


def redefinir_senha(login: str, nova_senha: str) -> None:
    """Define uma nova senha definitiva para o usuário.

    Reset administrativo direto (ex.: suporte redefinindo a senha de
    um usuário). ``temporary=False`` define a senha como definitiva —
    diferente de ``UPDATE_PASSWORD`` via required action (usada em
    ``disparar_redefinicao_senha``), não força troca no próximo
    login, pois quem está definindo a senha aqui é uma ação
    administrativa explícita, não um esquecimento do usuário.

    ``set_user_password`` só troca a senha — não remove uma
    ``UPDATE_PASSWORD`` já presente em ``requiredActions`` do usuário
    (ex.: usuário criado pelo ETL com senha inicial temporária). Sem
    limpar essa lista, o password grant do Gateway continua recusado
    com ``invalid_grant: Account is not fully set up`` mesmo após a
    senha definitiva ser aplicada.

    Args:
        login: RF, CPF ou username do usuário no Keycloak.
        nova_senha: Nova senha a ser definida.

    Raises:
        KeycloakGetError: Se o usuário não existir no realm.
    """
    admin = obter_admin_keycloak()
    user_id = _resolver_user_id(admin, login)
    admin.set_user_password(
        user_id=user_id, password=nova_senha, temporary=False
    )
    admin.update_user(user_id=user_id, payload={"requiredActions": []})


def buscar_usuario_por_login(admin: Any, login: str) -> dict[str, Any] | None:
    """Busca a conta do usuário por username, RF ou CPF.

    Mesma estratégia de busca do comando ``validar_login``: tenta
    username exato primeiro, depois os atributos customizados ``rf``
    e ``cpf`` (a plataforma usa RF/CPF como username na maioria dos
    casos, mas nem sempre).

    Args:
        admin: Cliente KeycloakAdmin autenticado.
        login: RF, CPF, e-mail ou username do usuário.

    Returns:
        Dados brutos da conta no Keycloak, ou ``None`` se não
        encontrada.
    """
    queries = [
        {"username": login, "exact": True},
        {"q": f"rf:{login}"},
        {"q": f"cpf:{login}"},
    ]
    if "@" in login:
        queries.append({"email": login, "exact": True})

    for query in queries:
        usuarios = admin.get_users(query=query)
        if usuarios:
            resultado: dict[str, Any] = usuarios[0]
            return resultado
    return None


def decodificar_claims_token(token: str) -> dict[str, Any]:
    """Decodifica o payload de um JWT sem validar a assinatura.

    Seguro neste contexto porque o token acabou de ser emitido pelo
    próprio Keycloak na mesma chamada (``kc_openid.token()``) — não é
    um token recebido de terceiros que precisaria de verificação.
    Usado tanto para extrair ``realm_access``/``resource_access``
    (roles) do access token quanto o ``sub`` (user id) do refresh
    token, quando não há outra forma de identificar o usuário na
    operação em questão (ex.: encerramento de sessão, que só recebe
    o refresh token).

    Args:
        token: JWT retornado por ``KeycloakOpenID.token()`` (access
            ou refresh token).

    Returns:
        Claims do token, ou ``{}`` se não for possível decodificar.
    """
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims: dict[str, Any] = json.loads(base64.urlsafe_b64decode(payload))
        return claims
    except (IndexError, ValueError):
        return {}


class EmissaoTokenError(Exception):
    """A emissão do token falhou antes de produzir uma resposta válida."""


def _credenciais_rejeitadas(erro: Exception) -> bool:
    """Reconhece uma recusa de credenciais no grant de senha.

    Args:
        erro: Falha da operação de emissão do token.

    Returns:
        Verdadeiro somente para a recusa OAuth de credenciais do usuário.
    """
    if not isinstance(erro, KeycloakError) or erro.response_code not in (
        400,
        401,
    ):
        return False
    try:
        dados = json.loads(erro.response_body or b"{}")
    except ValueError:
        return False
    return isinstance(dados, dict) and dados.get("error") == "invalid_grant"


def autenticar(login: str, senha: str) -> dict[str, Any]:
    """Autentica um usuário no Keycloak via OpenID Connect.

    Resolve o ``username`` real a partir do ``login`` informado (que
    pode ser RF, CPF, e-mail ou o próprio username) e efetua login
    via grant type ``password`` — mesmo fluxo do comando
    ``validar_login``, mas sem resetar senha: aqui a senha informada
    pelo usuário é usada como está.

    Args:
        login: RF, CPF, e-mail ou username do usuário.
        senha: Senha em texto plano.

    Returns:
        Dicionário com ``autenticado`` e, em caso de sucesso,
        os dados da conta, incluindo ``kc_user_id`` (identificador
        interno do Keycloak), ``id_coresso`` (identificador original
        do CoreSSO), ``username``, ``nome``,
        ``email``, ``ativo``, ``cpf`` e ``rf``.
        Inclui também ``roles`` e os tokens de autenticação
        (``access_token``, ``refresh_token`` e ``expires_in``).
        Retorna ``autenticado=False`` para usuário ausente ou recusado.

    Raises:
        KeycloakError: Se a consulta da conta falhar.
        EmissaoTokenError: Se a emissão falhar por motivo técnico.
    """
    admin = obter_admin_keycloak()
    conta = buscar_usuario_por_login(admin, login)
    if not conta:
        return {"autenticado": False, "erro": ERRO_USUARIO_NAO_ENCONTRADO}

    kc_openid = obter_openid_keycloak()

    try:
        token = kc_openid.token(conta.get("username", login), senha)
    except Exception as exc:
        if _credenciais_rejeitadas(exc):
            return {"autenticado": False, "erro": str(exc)}
        raise EmissaoTokenError from exc

    if not isinstance(token, dict):
        raise EmissaoTokenError

    atributos = conta.get("attributes", {})
    nome = " ".join(
        filter(None, [conta.get("firstName"), conta.get("lastName")])
    )
    claims = decodificar_claims_token(token.get("access_token", ""))
    return {
        "autenticado": True,
        "kc_user_id": str(conta.get("id", "")),
        "username": conta.get("username", ""),
        "nome": nome,
        "email": conta.get("email"),
        "ativo": bool(conta.get("enabled")),
        "cpf": (atributos.get("cpf") or [None])[0],
        "rf": (atributos.get("rf") or [None])[0],
        "id_coresso": (atributos.get("id_coresso") or [None])[0],
        "roles": {
            "realm_access": claims.get("realm_access", {}),
            "resource_access": claims.get("resource_access", {}),
        },
        "access_token": token.get("access_token", ""),
        "refresh_token": token.get("refresh_token", ""),
        "expires_in": token.get("expires_in"),
    }


def encerrar_sessao(refresh_token: str) -> dict[str, Any]:
    """Invalida a sessão associada ao refresh token informado.

    Equivale ao endpoint OIDC padrão do Keycloak
    (``/protocol/openid-connect/logout``), chamado com o mesmo client
    de login usado em ``autenticar`` — não um endpoint próprio deste
    serviço, o Keycloak é quem de fato encerra a sessão e emite o
    evento ``LOGOUT``.

    Args:
        refresh_token: Refresh token obtido no login, retornado por
            ``autenticar``.

    Returns:
        Dict com ``encerrada`` (``True`` se o Keycloak confirmou o
        encerramento; ``False`` se o token já estava inválido/
        expirado — não é considerado erro, o resultado prático já é
        o mesmo) e ``kc_user_id`` (extraído do próprio refresh token,
        usado para o gatilho de auditoria; ``None`` se não for
        possível decodificar).
    """
    from keycloak.exceptions import KeycloakPostError

    kc_user_id = decodificar_claims_token(refresh_token).get("sub")

    kc_openid = obter_openid_keycloak()

    try:
        kc_openid.logout(refresh_token)
    except KeycloakPostError:
        return {"encerrada": False, "kc_user_id": kc_user_id}
    return {"encerrada": True, "kc_user_id": kc_user_id}


def obter_dados_usuario(login: str) -> dict[str, Any] | None:
    """Busca os dados cadastrais de um usuário no Keycloak.

    Não inclui ``roles``: montá-las aqui exigiria iterar todos os
    clients do realm via Admin API (~9 chamadas), pois este fluxo não
    tem um access token próprio do usuário para ler os claims direto
    do JWT (diferente de ``autenticar``). Testado e descartado por
    lentidão — Token Exchange (RFC 8693) também não está disponível
    nesta instância do Keycloak (``Standard token exchange is not
    enabled for the requested client``).

    Args:
        login: RF, CPF, e-mail ou username do usuário.

    Returns:
        Dict com ``kc_user_id``, ``username``, ``nome``, ``email``,
        ``ativo``, ``cpf`` e ``rf``, ou ``None`` se não encontrado.
    """
    admin = obter_admin_keycloak()
    conta = buscar_usuario_por_login(admin, login)
    if not conta:
        return None

    atributos = conta.get("attributes", {})
    nome = " ".join(
        filter(None, [conta.get("firstName"), conta.get("lastName")])
    )
    return {
        "kc_user_id": str(conta.get("id", "")),
        "username": conta.get("username", ""),
        "nome": nome,
        "email": conta.get("email"),
        "ativo": bool(conta.get("enabled")),
        "cpf": (atributos.get("cpf") or [None])[0],
        "rf": (atributos.get("rf") or [None])[0],
    }


def autenticar_client(
    client_id: str,
    client_secret: str,
) -> dict[str, Any]:
    """Autentica um client no Keycloak via Client Credentials.

    Realiza a autenticação machine-to-machine.
    Esse fluxo não envolve usuário, senha ou sessão SSO.

    O access token retornado representa a Service Account associada
    ao client autenticado no Keycloak.

    Args:
        client_id: Identificador público do client no Keycloak.
        client_secret: Credencial secreta associada ao client.

    Returns:
        Dicionário contendo o resultado da autenticação.

        Em caso de sucesso, contém:
            autenticado: Indica que a autenticação foi concluída.
            access_token: Access token emitido pelo Keycloak.
            expires_in: Tempo de validade do token, em segundos.
            token_type: Tipo do token retornado.

        Em caso de falha, contém:
            autenticado: Indica que a autenticação falhou.
            erro: Mensagem descritiva da falha.
    """
    keycloak_openid = KeycloakOpenID(
        server_url=settings.KEYCLOAK_URL_SERVIDOR,
        client_id=client_id,
        client_secret_key=client_secret,
        realm_name=settings.KEYCLOAK_REALM,
        verify=settings.KEYCLOAK_VERIFICAR_SSL,
    )

    try:
        token = keycloak_openid.token(
            grant_type="client_credentials",
        )
    except (KeycloakAuthenticationError, KeycloakPostError) as exc:
        return {
            "autenticado": False,
            "erro": _obter_erro_autenticacao_client(exc),
        }

    return {
        "autenticado": True,
        "access_token": token.get("access_token", ""),
        "expires_in": token.get("expires_in"),
        "token_type": token.get("token_type", _TOKEN_TYPE_BEARER),
    }


def validar_token_client(token: str) -> dict[str, Any]:
    """Valida um access token emitido pelo Keycloak.

    Valida a assinatura e as claims temporais do JWT utilizando
    as configurações do realm do Keycloak.

    Args:
        token: Access token JWT a ser validado.

    Returns:
        Dicionário contendo o resultado da validação.

        Para um token válido, retorna ``valido=True``, as claims
        decodificadas e ``expirado=False``.

        Para um token expirado, retorna ``valido=False`` e
        ``expirado=True``.

        Para outros tokens inválidos, retorna ``valido=False`` e
        ``expirado=False``.
    """
    keycloak_openid = KeycloakOpenID(
        server_url=settings.KEYCLOAK_URL_SERVIDOR,
        realm_name=settings.KEYCLOAK_REALM,
        client_id="",
        verify=settings.KEYCLOAK_VERIFICAR_SSL,
    )

    try:
        claims = keycloak_openid.decode_token(
            token,
            validate=True,
        )
    except JWTExpired:
        return {
            "valido": False,
            "expirado": True,
            "claims": {},
            "detalhe": "Token expirado.",
        }
    except (ValueError, KeyError):
        return {
            "valido": False,
            "expirado": False,
            "claims": {},
            "detalhe": "Token inválido.",
        }

    return {
        "valido": True,
        "expirado": False,
        "claims": claims,
    }


def _obter_erro_autenticacao_client(
    exc: KeycloakAuthenticationError | KeycloakPostError,
) -> str:
    """Trata um erro do Keycloak em uma mensagem de domínio.

    Args:
        exc: Exceção retornada pelo Keycloak durante a autenticação.

    Returns:
        Mensagem segura e amigável descrevendo a falha.
    """
    erro = str(exc).lower()

    if "client not enabled to retrieve service account" in erro:
        return (
            "O client não está habilitado para autenticação via "
            "Client Credentials. Verifique se 'Service Accounts Roles' "
            "está habilitado no Keycloak."
        )

    if "invalid_client" in erro or "unauthorized_client" in erro:
        return "Client ID ou Client Secret inválidos."

    return "Não foi possível autenticar o client no Keycloak."
