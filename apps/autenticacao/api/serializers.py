"""Serializers do fluxo de login e níveis de acesso.

Contratos de entrada/saída espelham o comportamento observado no
Swagger da API/EOL legada (``tasks/swaggere_eol.json``, tags
``Autenticacao`` e ``AutenticacaoSGP``), servindo como base estável
para o roteamento ao SME-Identidade-Token-Microsservico enquanto
este último está em desenvolvimento.
"""

from typing import Any

from rest_framework import serializers

_AJUDA_LOGIN = "RF, CPF ou login do usuário."


class _TextoCredencial(serializers.CharField):
    """Exige texto e evita a conversão implícita de números em credenciais."""

    default_error_messages = {
        "required": "Este campo é obrigatório.",
        "null": "Preencha este campo.",
        "blank": "Preencha este campo.",
        "invalid": "Informe um texto.",
    }

    def to_internal_value(self, data: object) -> str:
        """Valida o tipo e o conteúdo antes de aplicar a normalização.

        Args:
            data: Valor recebido no campo.

        Returns:
            Texto validado pelo campo.

        Raises:
            serializers.ValidationError: Se o valor não for texto preenchido.
        """
        if not isinstance(data, str):
            self.fail("invalid")
        if not data.strip():
            self.fail("blank")
        return super().to_internal_value(data)


class LoginRequestSerializer(serializers.Serializer):
    """Valida as credenciais do login nativo antes de consultar o provedor."""

    login = _TextoCredencial(help_text=_AJUDA_LOGIN)
    senha = _TextoCredencial(
        write_only=True,
        trim_whitespace=False,
        help_text="Senha do usuário, incluindo eventuais espaços.",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Rejeita apenas o par de exemplo gerado pelo Swagger.

        Args:
            attrs: Credenciais já validadas por campo.

        Returns:
            Credenciais para autenticação.

        Raises:
            serializers.ValidationError: Se o exemplo não foi preenchido.
        """
        if attrs["login"] == "string" and attrs["senha"] == "string":
            raise serializers.ValidationError(
                "Substitua os valores de exemplo pelo login e pela senha."
            )
        return attrs


class LogoutRequestSerializer(serializers.Serializer):
    """Solicitação de encerramento de sessão.

    O ``refresh_token`` é o mesmo devolvido por ``LoginResponseSerializer``
    — o Gateway não mantém sessão própria, então encerrar a sessão
    do usuário depende de repassar esse token ao Keycloak.
    """

    refresh_token = serializers.CharField(
        write_only=True,
        help_text="Refresh token obtido no login.",
    )


class LogoutResponseSerializer(serializers.Serializer):
    """Confirmação do encerramento de sessão."""

    situacao = serializers.CharField(default="sessao_encerrada")


class PerfilSerializer(serializers.Serializer):
    """Perfil de acesso vinculado a um usuário em um sistema."""

    id = serializers.UUIDField()
    sistema_id = serializers.IntegerField()
    nome = serializers.CharField()
    ativo = serializers.BooleanField()


class ModuloPermissaoSerializer(serializers.Serializer):
    """Permissões CRUD de um módulo concedidas por um perfil de acesso.

    Espelha a estrutura real de origem no CoreSSO
    (``SYS_GrupoPermissao``/``SYS_Modulo``): a permissão é concedida
    por sistema e módulo, com quatro ações independentes — não existe
    um "código de permissão" único no legado.
    """

    sistema_id = serializers.IntegerField()
    sistema_nome = serializers.CharField()
    modulo_id = serializers.IntegerField()
    modulo_nome = serializers.CharField()
    consultar = serializers.BooleanField()
    inserir = serializers.BooleanField()
    alterar = serializers.BooleanField()
    excluir = serializers.BooleanField()


class LoginResponseSerializer(serializers.Serializer):
    """Identidade autenticada e tokens OIDC do provedor de autenticação."""

    kc_user_id = serializers.CharField()
    username = serializers.CharField()
    nome = serializers.CharField()
    email = serializers.CharField(allow_null=True, required=False)
    ativo = serializers.BooleanField()
    cpf = serializers.CharField(allow_null=True, required=False)
    rf = serializers.CharField(allow_null=True, required=False)
    roles = serializers.DictField(
        help_text=(
            "realm_access/resource_access extraídos do access token,"
            " conforme os protocol mappers configurados no client"
            " Keycloak (formato bruto do Keycloak, sem filtragem)."
        )
    )
    access_token = serializers.CharField()
    refresh_token = serializers.CharField()
    expires_in = serializers.IntegerField(allow_null=True, required=False)


class PerfisPorLoginResponseSerializer(serializers.Serializer):
    """Perfis consolidados de um usuário.

    Equivale ao ``RetornoPerfisPorLoginDto``
    (``GET /api/AutenticacaoSgp/CarregarPerfisPorLogin/{login}``).
    """

    rf = serializers.CharField(allow_null=True, required=False)
    perfis = PerfilSerializer(many=True)


class SistemaSerializer(serializers.Serializer):
    """Sistema distinto ao qual um usuário tem acesso."""

    sistema_id = serializers.IntegerField()
    sistema_nome = serializers.CharField()


class SistemasPorLoginResponseSerializer(serializers.Serializer):
    """Sistemas distintos aos quais um usuário tem acesso.

    Equivale ao novo endpoint
    ``GET /usuarios/{login}/sistemas/``, que consulta a lista de
    sistemas consolidada pelo SME-Identidade-Token-Microsservico
    (``GET /api/v1/perfis/{usuario_id}/sistemas/``).
    """

    sistemas = SistemaSerializer(many=True)


class DadosAcessoResponseSerializer(serializers.Serializer):
    """Contexto de acesso completo de um usuário em um perfil.

    Equivale ao ``RetornoDadosAcessoUsuarioSgpDTO``
    (``GET /api/AutenticacaoSgp/CarregarDadosAcesso/usuarios/
    {login}/perfis/{perfil}``). O ``token`` aqui é o JWT
    enriquecido — composto pelo auth-gateway-ms a partir dos
    dados retornados pelo token-ms, não emitido por este serviço.
    """

    token = serializers.CharField()
    data_expiracao_token = serializers.DateTimeField()
    permissoes = ModuloPermissaoSerializer(many=True)


class ValidarTokenRequestSerializer(serializers.Serializer):
    """Token enriquecido a ser validado.

    Repassado como está para o Token-MS, que é quem assina o token e
    detém a chave necessária para validar a assinatura.
    """

    token = serializers.CharField(
        help_text="Token enriquecido obtido na consulta de acesso por perfil."
    )


class ValidarTokenResponseSerializer(serializers.Serializer):
    """Resultado da validação de um token enriquecido.

    Equivale ao retorno de
    ``POST /identidade-token/api/v1/token/validar/`` no Token-MS —
    este endpoint só repassa a chamada, sem transformar o resultado.
    """

    valido = serializers.BooleanField()
    expirado = serializers.BooleanField()
    claims = serializers.DictField(
        required=False,
        help_text=(
            "Claims decodificadas do token, incluindo vinculos/perfis/"
            "permissoes — presente apenas quando ``valido`` é ``true``."
        ),
    )


class DadosUsuarioResponseSerializer(serializers.Serializer):
    """Dados cadastrais de um usuário, consultados direto no Keycloak.

    Equivale ao ``DadosUsuarioDTO``
    (``GET /api/AutenticacaoSgp/{login}/dados``).
    """

    kc_user_id = serializers.CharField()
    username = serializers.CharField()
    nome = serializers.CharField()
    email = serializers.CharField(allow_null=True, required=False)
    ativo = serializers.BooleanField()
    cpf = serializers.CharField(allow_null=True, required=False)
    rf = serializers.CharField(allow_null=True, required=False)


class RecuperarSenhaRequestSerializer(serializers.Serializer):
    """Solicitação de recuperação de senha.

    Equivale a
    ``POST /api/v1/autenticacao/RecuperarSenha/usuario``. Delega
    integralmente ao Keycloak: nenhum token de recuperação é gerado
    por este serviço, o Keycloak envia o e-mail com o link.
    """

    login = serializers.CharField(help_text=_AJUDA_LOGIN)


class AlterarSenhaRequestSerializer(serializers.Serializer):
    """Solicitação de redefinição administrativa de senha.

    Equivale a ``POST /api/AutenticacaoSgp/AlterarSenha``. Define
    uma senha definitiva no Keycloak — não exige troca no próximo
    login.
    """

    login = serializers.CharField(help_text=_AJUDA_LOGIN)
    senha = serializers.CharField(
        write_only=True,
        help_text="Nova senha (transporte HTTPS).",
    )


class AlterarEmailRequestSerializer(serializers.Serializer):
    """Solicitação de alteração de e-mail.

    Equivale a ``POST /api/AutenticacaoSgp/AlterarEmail``. Atualiza
    o e-mail no Keycloak e reabre a verificação — o e-mail anterior
    deixa de ser considerado verificado até o usuário confirmar o
    novo endereço.
    """

    login = serializers.CharField(help_text=_AJUDA_LOGIN)
    email = serializers.EmailField(help_text="Novo endereço de e-mail.")


class LogoutNotificacaoRequestSerializer(serializers.Serializer):
    """Notificação de logout global recebida do SSO-Microsservico.

    Endpoint de teste E2E do mecanismo de logout global do SSO-MS: o
    Gateway não mantém sessão própria (ver ``LogoutView``), então
    apenas confirma o recebimento da notificação, sem invalidar nada
    localmente.
    """

    sessao_id = serializers.CharField()
    login = serializers.CharField()
    kc_user_id = serializers.CharField()


class OperacaoConfirmadaResponseSerializer(serializers.Serializer):
    """Confirmação genérica de que uma operação foi disparada.

    Usada nas rotas de gestão de credencial, cujo efeito real
    (envio de e-mail, troca de senha) ocorre de forma assíncrona no
    Keycloak — a resposta apenas confirma que a solicitação foi
    aceita e encaminhada.
    """

    situacao = serializers.CharField(default="solicitacao_enviada")


class AlterarEmailResponseSerializer(serializers.Serializer):
    """Confirmação da alteração de e-mail, com resultado da verificação.

    ``update_user`` (troca do e-mail) e ``send_verify_email`` (envio
    da notificação) não são atômicos no Keycloak — se a notificação
    falhar depois do e-mail já ter sido trocado, o cliente precisa
    saber disso em vez de receber um erro genérico que sugere que
    nada foi aplicado.
    """

    situacao = serializers.CharField(default="email_alterado")
    verificacao_enviada = serializers.BooleanField(
        help_text=(
            "False se o e-mail foi alterado mas o envio da"
            " notificação de verificação falhou — a troca já foi"
            " aplicada mesmo assim; repita a operação com o mesmo"
            " e-mail para reenviar a verificação."
        )
    )


class ClientTokenRequestSerializer(serializers.Serializer):
    """Valida as credenciais de um client para obtenção de token.

    O serializer recebe as credenciais necessárias para autenticação
    machine-to-machine via Client Credentials.

    Attributes:
        client_id: Identificador do client configurado no Keycloak.
        client_secret: Credencial secreta associada ao client.
    """

    client_id = serializers.CharField(
        required=True,
        allow_blank=False,
        write_only=True,
    )
    client_secret = serializers.CharField(
        required=True,
        allow_blank=False,
        write_only=True,
    )


class ClientTokenResponseSerializer(serializers.Serializer):
    """Representa o token de acesso emitido para um client.

    Attributes:
        access_token: Access token emitido pelo Keycloak.
        token_type: Tipo do token retornado, normalmente ``Bearer``.
        expires_in: Tempo de validade do token, em segundos.
    """

    access_token = serializers.CharField(read_only=True)
    token_type = serializers.CharField(read_only=True)
    expires_in = serializers.IntegerField(read_only=True)


class ValidarClientTokenRequestSerializer(serializers.Serializer):
    """Valida os dados necessários para verificar um access token.

    Attributes:
        token: Access token JWT que será submetido à validação.
    """

    token = serializers.CharField(
        required=True,
        allow_blank=False,
        write_only=True,
    )


class ValidarClientTokenResponseSerializer(serializers.Serializer):
    """Representa o resultado da validação de um access token.

    Attributes:
        valido: Indica se o token foi validado com sucesso.
        expirado: Indica se o token está expirado.
        claims: Claims extraídas do token quando disponíveis.
        detalhe: Mensagem descritiva quando o token não é válido.
    """

    valido = serializers.BooleanField(read_only=True)
    expirado = serializers.BooleanField(read_only=True)
    claims = serializers.DictField(
        required=False,
        read_only=True,
    )
    detalhe = serializers.CharField(
        required=False,
        read_only=True,
    )
