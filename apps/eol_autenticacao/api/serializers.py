"""Contratos de entrada e saída da autenticação legada."""

from typing import Any, cast

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.eol_autenticacao.services.autenticacao import DadosAutenticacao


@extend_schema_field({"type": "string", "example": ""})
class TextoSemValorInicial(serializers.CharField):
    """Campo obrigatório exibido sem preenchimento inicial no Swagger."""


class ValidarContaRequestSerializer(serializers.Serializer):
    """Identifica a conta a confirmar no provedor de identidade."""

    id_conta = serializers.CharField()
    login = serializers.CharField(trim_whitespace=False)


class ValidarContaResponseSerializer(serializers.Serializer):
    """Indica se o login corresponde à conta ativa informada."""

    valida = serializers.BooleanField()


class AutenticacaoExternaRequestSerializer(serializers.Serializer):
    """Recebe as credenciais e o sistema da autenticação externa."""

    usuario = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
        trim_whitespace=False,
    )
    senha = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
        trim_whitespace=False,
        write_only=True,
    )
    codigoSistema = serializers.IntegerField(
        required=False,
        default=0,
        min_value=-(2**63),
        max_value=2**63 - 1,
    )


class CargoExternoSerializer(serializers.Serializer):
    """Representa um cargo ou uma função sobreposta."""

    codigo = serializers.IntegerField()
    nome = serializers.CharField(trim_whitespace=False)


class UnidadeExternaSerializer(serializers.Serializer):
    """Representa uma unidade de lotação ou exercício."""

    codigo = serializers.CharField(trim_whitespace=False)
    nomeUnidade = serializers.CharField(trim_whitespace=False)


class DadosFuncionaisExternosSerializer(serializers.Serializer):
    """Valida o contrato funcional do MS-Abrangência."""

    cargos = CargoExternoSerializer(many=True, allow_null=True)
    cargosSobrePosto = CargoExternoSerializer(
        many=True,
        allow_null=True,
    )
    unidadesLotacao = UnidadeExternaSerializer(
        many=True,
        allow_null=True,
    )
    unidadeExercicio = UnidadeExternaSerializer(allow_null=True)


class RetornoUsuarioExternoSerializer(serializers.Serializer):
    """Serializa os campos de RetornoUsuarioExternoDTO."""

    usuarioId = serializers.UUIDField(read_only=True)
    nome = serializers.CharField(allow_null=True, read_only=True)
    codigoRf = serializers.CharField(allow_null=True, read_only=True)
    numeroDocumento = serializers.CharField(
        allow_null=True,
        read_only=True,
    )
    email = serializers.CharField(allow_null=True, read_only=True)
    perfis = serializers.ListField(
        child=serializers.UUIDField(),
        read_only=True,
    )
    cargos = CargoExternoSerializer(
        many=True,
        allow_null=True,
        read_only=True,
    )
    cargosSobrePosto = CargoExternoSerializer(
        many=True,
        allow_null=True,
        read_only=True,
    )
    unidadesLotacao = UnidadeExternaSerializer(
        many=True,
        allow_null=True,
        read_only=True,
    )
    unidadeExercicio = UnidadeExternaSerializer(
        allow_null=True,
        read_only=True,
    )


class ValidarLoginRequestSerializer(serializers.Serializer):
    """Serializador para validar o login do usuário."""

    login = serializers.CharField(
        required=True,
        help_text="Login cadastrado do usuário, normalmente RF ou CPF.",
        max_length=20,
    )


class AutenticarSemSenhaResponseSerializer(serializers.Serializer):
    """Representa os dados do usuário no contrato de autenticação EOL."""

    usuarioId = serializers.UUIDField(
        source="usuario_id",
        help_text="UUID da conta no CoreSSO.",
    )
    status = serializers.SerializerMethodField()
    nome = serializers.CharField(
        allow_blank=True,
        help_text="Nome completo do usuário.",
    )
    codigoRf = serializers.CharField(
        source="codigo_rf",
        help_text="RF cadastrado ou o login quando o RF estiver ausente.",
    )

    @extend_schema_field(serializers.ChoiceField(choices=[1, 5]))
    def get_status(self, dados: DadosAutenticacao) -> int:
        """Traduz a situação da credencial para o contrato sem senha."""
        return 5 if dados.precisa_atualizar_senha else 1


class AutenticarRequestSerializer(ValidarLoginRequestSerializer):
    """Valida as credenciais aceitas pelo POST legado."""

    senha = serializers.CharField(
        help_text="Senha do usuário.",
        max_length=100,
        trim_whitespace=False,
        write_only=True,
    )

    def to_internal_value(self, data: object) -> dict[str, Any]:
        """Normaliza os nomes de campos enviados pelo cliente legado."""
        if isinstance(data, dict):
            data = data.copy()
            for campo in ("login", "senha"):
                legado = campo.capitalize()
                if campo not in data and legado in data:
                    data[campo] = data[legado]
        return cast(dict[str, Any], super().to_internal_value(data))


class AutenticarResponseSerializer(AutenticarSemSenhaResponseSerializer):
    """Representa os dados de autenticação esperados pelo SGP."""

    nome = serializers.CharField(
        allow_blank=True,
        allow_null=True,
        help_text="Nome completo do usuário.",
    )
    codigoRf = serializers.CharField(
        source="codigo_rf",
        allow_null=True,
        help_text="RF cadastrado ou o login quando o RF estiver ausente.",
    )

    @extend_schema_field(
        serializers.ChoiceField(
            choices=[
                (0, "OK"),
                (1, "Senha padrão"),
                (4, "Usuário não encontrado"),
            ]
        )
    )
    def get_status(self, dados: DadosAutenticacao) -> int:
        """Traduz o resultado para os códigos do POST legado."""
        if not dados.ativo:
            return 4
        return 1 if dados.senha_padrao else 0
