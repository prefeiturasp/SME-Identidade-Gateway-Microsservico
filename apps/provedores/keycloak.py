"""Adaptador que traduz o contrato de identidade para a API do Keycloak."""

import json
import re
from collections.abc import Callable
from dataclasses import asdict
from typing import Any
from uuid import UUID, uuid4

from django.conf import settings
from keycloak import KeycloakOpenID
from keycloak.exceptions import (
    KeycloakAuthenticationError,
    KeycloakError,
    KeycloakGetError,
    KeycloakPostError,
    KeycloakPutError,
)
from requests.exceptions import Timeout  # type: ignore[import-untyped]

from apps.autenticacao.keycloak_admin import (
    buscar_usuario_por_login,
)
from apps.provedores.contratos import (
    ResultadoValidacaoCredenciais,
    UsuarioIdentidade,
    UsuarioIdentidadeCompatibilidade,
)
from apps.provedores.excecoes import (
    AlteracaoNomeRejeitadaError,
    AlteracaoSenhaRejeitadaError,
    ConsultaUsuariosIndisponivelError,
    ContaJaExisteError,
    ContaNaoEncontradaError,
    PoliticaSenhaIncompativelError,
    ProvedorIndisponivelError,
    SenhaForaPoliticaError,
    SenhaNoHistoricoError,
    TempoLimiteProvedorError,
)

_ATUALIZAR_SENHA = "UPDATE_PASSWORD"


class ProvedorKeycloak:
    """Implementa as operações de identidade usando o SDK do Keycloak."""

    def __init__(self) -> None:
        """Inicializa o adaptador sem abrir conexão com o provedor."""
        self._admin: Any = None
        self._openid: KeycloakOpenID | None = None

    @property
    def contexto(self) -> str:
        """Retorna o realm usado como contexto de identidade.

        Returns:
            Nome do realm configurado para este adaptador.
        """
        return str(settings.KEYCLOAK_REALM)

    @property
    def _cliente(self) -> Any:
        """Obtém o cliente administrativo desta instância.

        Returns:
            Cliente do SDK, criado somente na primeira chamada remota.
        """
        if self._admin is None:
            self._admin = self._obter_admin_keycloak(max_retries=0)
        return self._admin

    @property
    def _cliente_openid(self) -> KeycloakOpenID:
        """Obtém o cliente OpenID desta instância.

        Returns:
            Cliente do SDK, criado somente na primeira chamada remota.
        """
        if self._openid is None:
            self._openid = self._obter_openid_keycloak()
        return self._openid

    @staticmethod
    def _erro_operacao(erro: Exception) -> ProvedorIndisponivelError:
        """Distingue tempo limite confirmado de outras falhas do SDK."""
        if (
            isinstance(erro, Timeout | TimeoutError)
            or isinstance(erro.__cause__, Timeout | TimeoutError)
            or (isinstance(erro, KeycloakError) and erro.response_code == 504)
        ):
            return TempoLimiteProvedorError()
        return ProvedorIndisponivelError()

    def _executar[T](self, operacao: Callable[[], T]) -> T:
        """Traduz falhas técnicas sem expor exceções do SDK.

        Args:
            operacao: Chamada a executar no cliente do Keycloak.

        Returns:
            Resultado da operação administrativa.

        Raises:
            ProvedorIndisponivelError: Se houver falha técnica.
        """
        try:
            return operacao()
        except (KeycloakError, OSError) as erro:
            raise self._erro_operacao(erro) from erro

    def _buscar_conta_por_username(self, login: str) -> dict[str, Any] | None:
        """Busca o cadastro pelo username exato, ignorando a capitalização."""
        usuarios = self._executar(
            lambda: self._cliente.get_users(
                query={"username": login, "exact": True}
            )
        )
        if not isinstance(usuarios, list):
            raise ProvedorIndisponivelError
        login_normalizado = login.casefold()
        for usuario in usuarios:
            if not isinstance(usuario, dict) or not isinstance(
                usuario.get("username"), str
            ):
                raise ProvedorIndisponivelError
            if usuario["username"].casefold() == login_normalizado:
                return usuario
        return None

    def buscar_usuario_por_login(self, login: str) -> UsuarioIdentidade | None:
        """Consulta somente o username exato.

        Args:
            login: Login cadastrado da conta.

        Returns:
            Conta normalizada ou None se o username não existir.
        """
        conta = self._buscar_conta_por_username(login)
        return self._normalizar(conta) if conta is not None else None

    def buscar_usuario_compatibilidade(
        self, login: str
    ) -> UsuarioIdentidadeCompatibilidade | None:
        """Busca pelo login exato e inclui os atributos de compatibilidade.

        Args:
            login: Login cadastrado no Keycloak.

        Returns:
            Conta normalizada ou None quando ausente.

        Raises:
            ProvedorIndisponivelError: Se a consulta ou o cadastro falhar.
        """
        conta = self._buscar_conta_por_username(login)
        return self._normalizar_compatibilidade(conta) if conta else None

    def _consultar_conta_por_login(self, login: str) -> dict[str, Any] | None:
        """Resolve o login legado e traduz falhas do SDK."""
        try:
            return buscar_usuario_por_login(self._cliente, login)
        except KeycloakError as exc:
            raise ConsultaUsuariosIndisponivelError from exc

    def obter_id_por_login(self, login: str) -> str | None:
        """Resolve RF, CPF, e-mail ou username para o ID da conta."""
        conta = self._consultar_conta_por_login(login)
        return str(conta["id"]) if conta is not None else None

    def listar_ids_por_email(self, email: str) -> list[str]:
        """Consulta todas as contas do realm com o e-mail exato."""
        try:
            contas = self._cliente.get_users(
                query={"email": email, "exact": True}
            )
        except KeycloakError as exc:
            raise ConsultaUsuariosIndisponivelError from exc
        return [str(conta["id"]) for conta in contas]

    def consultar_dados_usuario(self, login: str) -> dict[str, Any] | None:
        """Busca os dados cadastrais por RF, CPF, e-mail ou username."""
        conta = self._consultar_conta_por_login(login)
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

    def _obter_conta(self, usuario_id: str) -> dict[str, Any]:
        """Consulta o cadastro bruto e traduz a ausência de conta.

        Args:
            usuario_id: Identificador da conta no realm.

        Returns:
            Cadastro do Keycloak para uso interno do adaptador.

        Raises:
            ContaNaoEncontradaError: Se o provedor responder 404.
            ProvedorIndisponivelError: Se ocorrer outra falha técnica.
        """
        try:
            conta = self._cliente.get_user(usuario_id)
        except (KeycloakError, OSError) as erro:
            if (
                isinstance(erro, KeycloakGetError)
                and erro.response_code == 404
            ):
                raise ContaNaoEncontradaError from erro
            raise self._erro_operacao(erro) from erro
        if not isinstance(conta, dict):
            raise ProvedorIndisponivelError
        return conta

    def obter_usuario(self, usuario_id: str) -> UsuarioIdentidade:
        """Consulta uma conta pelo ID persistido.

        Args:
            usuario_id: Identificador da conta no realm.

        Returns:
            Dados da conta convertidos para o contrato da aplicação.
        """
        return self._normalizar(self._obter_conta(usuario_id))

    def preparar_alteracao_senha(
        self, usuario_id: str, historico_minimo: int
    ) -> None:
        """Confere o histórico e remove apenas a troca obrigatória de senha.

        Args:
            usuario_id: Identificador da conta no realm.
            historico_minimo: Quantidade mínima de senhas anteriores.

        Raises:
            PoliticaSenhaIncompativelError: Se o histórico for insuficiente.
        """
        politica = self._executar(
            lambda: self._cliente.get_realm(self.contexto)
        ).get("passwordPolicy", "")
        historico = re.search(r"(?:^|\s)passwordHistory\((\d+)\)", politica)
        if not historico or int(historico[1]) < historico_minimo:
            raise PoliticaSenhaIncompativelError
        acoes = self._obter_conta(usuario_id).get("requiredActions", [])
        if "UPDATE_PASSWORD" in acoes:
            self._executar(
                lambda: self._cliente.update_user(
                    user_id=usuario_id,
                    payload={
                        "requiredActions": [
                            acao for acao in acoes if acao != "UPDATE_PASSWORD"
                        ]
                    },
                )
            )

    def alterar_senha(self, usuario_id: str, senha: str) -> None:
        """Define a senha e traduz rejeições confirmadas pelo Keycloak.

        Args:
            usuario_id: Identificador da conta no realm.
            senha: Nova credencial definitiva.

        Returns:
            None após a atualização da credencial.

        Raises:
            SenhaNoHistoricoError: Se o histórico impedir a reutilização.
            SenhaForaPoliticaError: Se a senha for recusada pela política.
            AlteracaoSenhaRejeitadaError: Se houver outra rejeição confirmada.
            ProvedorIndisponivelError: Se o resultado for incerto.
        """
        try:
            self._cliente.set_user_password(
                user_id=usuario_id, password=senha, temporary=False
            )
        except KeycloakPutError as erro:
            if erro.response_code != 400:
                raise ProvedorIndisponivelError from erro
            corpo = erro.response_body or b""
            resposta = (
                corpo.decode(errors="replace")
                if isinstance(corpo, bytes)
                else str(corpo)
            )
            if "invalidPasswordHistoryMessage" in resposta:
                raise SenhaNoHistoricoError from erro
            if "invalidPassword" in resposta:
                raise SenhaForaPoliticaError from erro
            raise AlteracaoSenhaRejeitadaError from erro
        except (KeycloakError, OSError) as erro:
            raise ProvedorIndisponivelError from erro

    def alterar_nome(self, usuario_id: str, nome: str) -> None:
        """Atualize o primeiro nome e os sobrenomes da conta no Keycloak.

        Args:
            usuario_id: Identificador da conta no realm.
            nome: Novo nome completo.

        Raises:
            AlteracaoNomeRejeitadaError: Se o nome for vazio ou rejeitado.
            ProvedorIndisponivelError: Se o resultado for incerto.
        """
        partes_nome = nome.split()
        if not partes_nome:
            raise AlteracaoNomeRejeitadaError("Informe um nome válido.")

        primeiro_nome, *sobrenomes = partes_nome
        try:
            self._cliente.update_user(
                user_id=usuario_id,
                payload={
                    "firstName": primeiro_nome,
                    "lastName": " ".join(sobrenomes),
                },
            )
        except (KeycloakError, OSError) as erro:
            if (
                isinstance(erro, KeycloakPutError)
                and erro.response_code == 400
            ):
                raise AlteracaoNomeRejeitadaError(
                    "O provedor rejeitou a alteração de nome."
                ) from erro
            raise self._erro_operacao(erro) from erro

    def alterar_email(
        self,
        conta: UsuarioIdentidade,
        email: str,
    ) -> None:
        """Atualiza o e-mail da conta no Keycloak.

        Args:
            conta: Conta identificada no realm.
            email: Novo endereço de e-mail.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
            ProvedorIndisponivelError: Se a alteração não puder ser concluída.
        """
        payload: dict[str, Any] = {"email": email}

        if conta.email != email:
            payload["emailVerified"] = False

        try:
            self._cliente.update_user(
                user_id=conta.id,
                payload=payload,
            )
        except (KeycloakError, OSError) as erro:
            if (
                isinstance(erro, KeycloakPutError)
                and erro.response_code == 404
            ):
                raise ContaNaoEncontradaError from erro

            raise self._erro_operacao(erro) from erro

    def ativar_usuario(self, conta_id: str) -> None:
        """Ativa a conta no Keycloak.

        Args:
            conta_id: Identificador da conta no contexto do provedor.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
            ProvedorIndisponivelError: Se a alteração não puder ser concluída.
        """
        try:
            self._cliente.enable_user(user_id=conta_id)
        except (KeycloakError, OSError) as erro:
            if (
                isinstance(erro, KeycloakPutError)
                and erro.response_code == 404
            ):
                raise ContaNaoEncontradaError from erro

            raise self._erro_operacao(erro) from erro

    def reiniciar_senha(
        self,
        conta: UsuarioIdentidade,
        senha: str,
        temporaria: bool = True,
    ) -> None:
        """Reinicia a senha da conta no Keycloak.

        Args:
            conta: Conta identificada no realm.
            senha: Senha padrão.
            temporaria: Indica se a senha deve ser temporária.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
            ProvedorIndisponivelError: Se a alteração não puder ser concluída.
        """
        try:
            self._cliente.set_user_password(
                user_id=conta.id, password=senha, temporary=temporaria
            )
        except (KeycloakError, OSError) as erro:
            if (
                isinstance(erro, KeycloakPutError)
                and erro.response_code == 404
            ):
                raise ContaNaoEncontradaError from erro

            raise self._erro_operacao(erro) from erro

    def limpar_historico_senhas_por_usuario(
        self,
        conta_id: str,
    ) -> int:
        """Limpa o histórico de senhas do usuário no Keycloak.

        Args:
            conta_id: Identificador da conta no contexto do provedor.

        Returns:
            Quantidade de registros removidos do histórico.

        Raises:
            ContaNaoEncontradaError: Se a conta não existir.
            ProvedorIndisponivelError: Se a operação falhar tecnicamente.
        """
        try:
            credenciais = self._cliente.get_credentials(conta_id)

            tipos_credenciais = ["password-history", "password"]

            historico_credenciais = [
                credencial
                for credencial in credenciais
                if credencial.get("type") in tipos_credenciais
            ]

            for credential in historico_credenciais:
                self._cliente.delete_credential(
                    user_id=conta_id,
                    credential_id=credential["id"],
                )

            return len(historico_credenciais)
        except (KeycloakError, OSError) as erro:
            if (
                isinstance(erro, KeycloakPutError)
                and erro.response_code == 404
            ):
                raise ContaNaoEncontradaError from erro

            raise self._erro_operacao(erro) from erro

    @classmethod
    def _normalizar(cls, conta: dict[str, Any]) -> UsuarioIdentidade:
        """Traduz o cadastro do Keycloak para os dados da aplicação.

        Args:
            conta: Cadastro bruto devolvido pelo SDK.

        Returns:
            Conta sem campos específicos do Keycloak.
        """
        return UsuarioIdentidade(
            id=str(conta["id"]),
            login=conta.get("username", ""),
            nome=" ".join(
                filter(None, [conta.get("firstName"), conta.get("lastName")])
            ),
            email=conta.get("email"),
            ativo=bool(conta.get("enabled", False)),
            rf=cls._atributo(conta, "rf"),
            cpf=cls._atributo(conta, "cpf"),
        )

    @staticmethod
    def _atributo(conta: dict[str, Any], nome: str) -> str | None:
        """Extrai um atributo textual, aceitando listas do Keycloak."""
        atributos = conta.get("attributes") or {}
        valor = atributos.get(nome)
        if isinstance(valor, list):
            valor = valor[0] if valor else None
        return valor if isinstance(valor, str) and valor else None

    def _conta_eh_valida(self, conta: dict[str, Any]) -> bool:
        """Confirma se a conta é elegível para autenticação."""
        usuario_id = conta.get("id")
        if not isinstance(usuario_id, str) or not usuario_id.strip():
            raise ProvedorIndisponivelError
        acoes = conta.get("requiredActions")
        if acoes is not None and not isinstance(acoes, list):
            raise ProvedorIndisponivelError
        atributos = conta.get("attributes")
        if atributos is not None and not isinstance(atributos, dict):
            raise ProvedorIndisponivelError
        if not isinstance(conta.get("enabled", False), bool) or any(
            conta.get(campo) is not None and not isinstance(conta[campo], str)
            for campo in ("firstName", "lastName")
        ):
            raise ProvedorIndisponivelError
        return True

    def _normalizar_compatibilidade(
        self, conta: dict[str, Any]
    ) -> UsuarioIdentidadeCompatibilidade:
        """Normalize o cadastro com os atributos usados pela API EOL."""
        self._conta_eh_valida(conta)
        acoes = tuple(conta.get("requiredActions") or ())
        return UsuarioIdentidadeCompatibilidade(
            **asdict(self._normalizar(conta)),
            id_coresso=self._atributo(conta, "id_coresso"),
            precisa_atualizar_senha=_ATUALIZAR_SENHA in acoes,
            acoes_obrigatorias=acoes,
        )

    def validar_credenciais(
        self, conta: UsuarioIdentidadeCompatibilidade, senha: str
    ) -> ResultadoValidacaoCredenciais:
        """Verifica a credencial pelo Direct Grant do Keycloak.

        Args:
            conta: Cadastro obtido previamente pelo login exato.
            senha: Credencial recebida do usuário.

        Returns:
            Resultado da validação, sem os tokens emitidos pelo Keycloak.

        Raises:
            TempoLimiteProvedorError: Se a operação exceder o tempo limite.
            ProvedorIndisponivelError: Se houver falha técnica.
        """
        try:
            token = self._cliente_openid.token(conta.login, senha)
        except (KeycloakPostError, KeycloakAuthenticationError) as erro:
            return self._tratar_recusa_credenciais(conta, erro)
        except (KeycloakError, OSError, TypeError) as erro:
            raise self._erro_operacao(erro) from erro

        if (
            not isinstance(token, dict)
            or not isinstance(token.get("access_token"), str)
            or not token["access_token"]
        ):
            raise ProvedorIndisponivelError
        return "credencial_valida"

    def _tratar_recusa_credenciais(
        self,
        conta: UsuarioIdentidadeCompatibilidade,
        erro: KeycloakError,
    ) -> ResultadoValidacaoCredenciais:
        """Interpreta uma recusa do fluxo de credenciais configurado."""
        if erro.response_code not in (400, 401):
            raise self._erro_operacao(erro) from erro
        try:
            corpo = json.loads(erro.response_body or b"{}")
        except ValueError as exc:
            raise ProvedorIndisponivelError from exc
        if (
            not isinstance(corpo, dict)
            or corpo.get("error") != "invalid_grant"
        ):
            raise ProvedorIndisponivelError from erro
        # Checar se o invalid Grant ocorreu
        # apenas por conta da troca obrigatória de senha.
        if (
            erro.response_code == 400
            and corpo.get("error_description") == "Account is not fully set up"
            and conta.ativo
            and conta.acoes_obrigatorias == (_ATUALIZAR_SENHA,)
        ):
            return "troca_obrigatoria"
        return "credencial_rejeitada"

    def criar_usuario(
        self,
        *,
        login: str,
        senha: str | None,
        nome: str,
        email: str | None,
        rf: str | None,
        cpf: str,
        com_senha_temporaria: bool = False,
    ) -> UsuarioIdentidadeCompatibilidade:
        """Cria a conta no Keycloak.

        Args:
            login: Login do usuário.
            senha: Senha inicial. Use None para criar a conta sem senha.
            nome: Nome completo do usuário.
            email: E-mail cadastrado, quando disponível.
            rf: Registro funcional confirmado no EOL, ou None para uma
                conta externa sem RF.
            cpf: CPF confirmado no EOL.
            com_senha_temporaria: Indica se a senha fornecida é temporária.

        Returns:
            Conta criada com os atributos de compatibilidade persistidos.

        Raises:
            ContaJaExisteError: Se houver conflito de cadastro.
            TempoLimiteProvedorError: Se a operação exceder o tempo limite.
            ProvedorIndisponivelError: Se o nome estiver vazio, a criação
                falhar ou a conta criada não puder ser confirmada.
        """
        partes_nome = nome.split()
        if not partes_nome:
            raise ProvedorIndisponivelError
        primeiro_nome, *sobrenomes = partes_nome
        atributos = {
            "cpf": [cpf],
            "fonte": ["eol"],
            "id_coresso": [str(uuid4())],
        }
        if rf is not None:
            atributos["rf"] = [rf]

        payload: dict[str, Any] = {
            "username": login,
            "enabled": True,
            "firstName": primeiro_nome,
            "lastName": " ".join(sobrenomes),
            "attributes": atributos,
        }
        if senha is not None:
            payload["credentials"] = [
                {
                    "type": "password",
                    "value": senha,
                    "temporary": com_senha_temporaria,
                }
            ]
        if email:
            payload["email"] = email

        usuario_id = self._criar_conta(payload)
        try:
            cadastro = self._obter_conta(usuario_id)
        except (ContaNaoEncontradaError, TypeError) as erro:
            raise ProvedorIndisponivelError from erro
        return self._normalizar_compatibilidade(cadastro)

    def _criar_conta(self, payload: dict[str, Any]) -> str:
        """Envia o cadastro e valida o identificador devolvido pelo SDK."""
        try:
            usuario_id = self._cliente.create_user(payload)
        except (KeycloakError, OSError) as erro:
            if (
                isinstance(erro, KeycloakPostError)
                and erro.response_code == 409
            ):
                raise ContaJaExisteError from erro
            raise self._erro_operacao(erro) from erro
        except (KeyError, TypeError, ValueError) as erro:
            # O SDK extrai o identificador do cabeçalho Location.
            raise ProvedorIndisponivelError from erro
        if not isinstance(usuario_id, str) or not usuario_id.strip():
            raise ProvedorIndisponivelError
        return usuario_id

    def _obter_admin_keycloak(self, max_retries: int = 1) -> Any:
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

    def _obter_openid_keycloak(self) -> KeycloakOpenID:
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

    def obter_id_por_coresso(self, usuario_id: UUID) -> str | None:
        """Consulta o identificador interno pelo UUID do CoreSSO.

        Args:
            usuario_id: Identificador original do usuário no CoreSSO.

        Returns:
            Identificador interno da conta ou None quando não encontrada.

        Raises:
            ProvedorIndisponivelError: Se a consulta falhar ou retornar
                dados inválidos ou ambíguos.
        """
        identificador = str(usuario_id)

        usuarios = self._executar(
            lambda: self._cliente.get_users(
                query={
                    "q": f"id_coresso:{identificador}",
                    "exact": True,
                    "max": 2,
                }
            )
        )

        if not isinstance(usuarios, list) or len(usuarios) > 1:
            raise ProvedorIndisponivelError

        if not usuarios:
            return None

        usuario = usuarios[0]

        if not isinstance(usuario, dict):
            raise ProvedorIndisponivelError

        id_coresso = self._atributo(usuario, "id_coresso")

        if (id_coresso or "").casefold() != identificador:
            return None

        conta_id = usuario.get("id")

        if not isinstance(conta_id, str) or not conta_id.strip():
            raise ProvedorIndisponivelError

        return conta_id
