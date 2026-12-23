"""Configuração Django do SME-Identidade-Gateway-Microsservico."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv(
    "DJANGO_SECRET_KEY", "django-inseguro-apenas-desenvolvimento"
)
DEBUG = os.getenv("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = [
    host.strip() for host in os.getenv("DJANGO_ALLOWED_HOSTS", "*").split(",")
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "apps.core",
    "apps.autenticacao",
    "apps.gestao_usuario",
    "apps.eol_autenticacao_sgp",
    "apps.eol_autenticacao",
    "apps.eol_autenticacao_sondagem",
]

MIDDLEWARE = [
    "sme_sidecar_sdk.integrations.django.ObservabilityMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.autenticacao.api_key.AutenticacaoApiKey",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
}

SPECTACULAR_SETTINGS = {"VERSION": "1.0.1"}

# Autenticação de serviço a serviço (mesmo padrão do ETL e esperado
# no Token-MS): header configurável comparado a uma chave fixa.
API_KEY = os.getenv("API_KEY", "")
API_KEY_HEADER = os.getenv("API_KEY_HEADER", "X-API-Key")

PROVEDOR_IDENTIDADE = os.getenv(
    "PROVEDOR_IDENTIDADE", "apps.provedores.keycloak.ProvedorKeycloak"
)
PROVEDOR_AUTORIZACAO = os.getenv(
    "PROVEDOR_AUTORIZACAO",
    "apps.provedores.autorizacao.ProvedorAutorizacaoKeycloak",
)

# SME-Identidade-Token-Microsservico — destino do roteamento de
# perfis/níveis de acesso (apps.autenticacao) e do health check
# estendido (apps.core.clientes.token_ms).
TOKEN_MS_URL = os.getenv("TOKEN_MS_URL", "http://token-ms:8000")
TOKEN_MS_TIMEOUT = float(os.getenv("TOKEN_MS_TIMEOUT", "10"))

# API Key própria para a chamada de serviço Gateway → Token-MS —
# distinta da API_KEY que os clientes usam para chamar o Gateway.
API_KEY_TOKEN_MS = os.getenv("API_KEY_TOKEN_MS", "")
API_KEY_TOKEN_MS_HEADER = os.getenv("API_KEY_TOKEN_MS_HEADER", "X-API-Key")

# Destino do gatilho de auditoria — só avisa atividade, não envia o
# evento em si. Timeout curto: o disparo ocorre dentro de fluxos que
# o usuário está esperando.
AUDIT_MS_URL = os.getenv("AUDIT_MS_URL", "")
AUDIT_MS_TIMEOUT = float(os.getenv("AUDIT_MS_TIMEOUT", "2"))

# API Key própria para a chamada de serviço Gateway → Audit-MS —
# distinta da API_KEY que os clientes usam para chamar o Gateway.
API_KEY_AUDIT_MS = os.getenv("API_KEY_AUDIT_MS", "")
API_KEY_AUDIT_MS_HEADER = os.getenv("API_KEY_AUDIT_MS_HEADER", "X-API-Key")

# Client M2M dedicado às operações administrativas do Gateway.
# Utiliza Service Account via client_credentials, com permissões
# específicas para consulta de identidades, gestão de credenciais
# e consulta de autorizações.
KEYCLOAK_URL_SERVIDOR = os.getenv(
    "KEYCLOAK_URL_SERVIDOR", "https://localhost:8080/"
)
KEYCLOAK_REALM = os.getenv("KEYCLOAK_REALM", "COTIC")
KEYCLOAK_GATEWAY_CLIENT_ID = os.getenv("KEYCLOAK_GATEWAY_CLIENT_ID", "")
KEYCLOAK_GATEWAY_CLIENT_SECRET = os.getenv(
    "KEYCLOAK_GATEWAY_CLIENT_SECRET", ""
)
KEYCLOAK_VERIFICAR_SSL = (
    os.getenv("KEYCLOAK_VERIFICAR_SSL", "true").lower() == "true"
)
KEYCLOAK_SUFIXO_CLIENT = os.getenv("KEYCLOAK_SUFIXO_CLIENT", "prod")

# Client OIDC dedicado à autenticação dos usuários finais e ao
# gerenciamento de sessões no Keycloak.
# Utiliza o fluxo password (Direct Access Grants) para emissão
# de tokens e o refresh token para encerramento de sessões.
# Client confidencial, exige client_secret e os protocol mappers
# de realm_access/resource_access para transporte das roles
# dos usuários.
KEYCLOAK_GATEWAY_OIDC_CLIENT_ID = os.getenv(
    "KEYCLOAK_GATEWAY_OIDC_CLIENT_ID", ""
)
KEYCLOAK_GATEWAY_OIDC_CLIENT_SECRET = os.getenv(
    "KEYCLOAK_GATEWAY_OIDC_CLIENT_SECRET", ""
)

EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO = os.getenv(
    "EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO"
)

# SME-Identidade-ETL — destino da gestão de usuário (criação,
# sincronização, concessão de acesso e consulta de identidade). O
# Gateway não fala com o Keycloak Admin API para provisionamento de
# identidade; delega inteiramente ao ETL, que já tem essa lógica.
# Inclui o prefixo "/identidade-etl" — é parte do roteamento do
# próprio ETL (config/urls.py:_PREFIXO), não um path de proxy externo.
ETL_URL = os.getenv("ETL_URL", "http://identidade-etl:8000/identidade-etl")
ETL_TIMEOUT = float(os.getenv("ETL_TIMEOUT", "30"))

# API Key própria para a chamada de serviço Gateway → ETL — distinta
# da API_KEY que os clientes usam para chamar o Gateway.
API_KEY_ETL = os.getenv("API_KEY_ETL", "")
API_KEY_ETL_HEADER = os.getenv("API_KEY_ETL_HEADER", "X-API-Key")

ABRANGENCIA_MS_URL = os.getenv("ABRANGENCIA_MS_URL", "")
API_KEY_ABRANGENCIA_MS = os.getenv("API_KEY_ABRANGENCIA_MS", "")

PROFESSORES_MS_URL = os.getenv("PROFESSORES_MS_URL", "")
API_KEY_PROFESSORES_MS = os.getenv("API_KEY_PROFESSORES_MS", "")
API_KEY_PROFESSORES_MS_HEADER = os.getenv(
    "API_KEY_PROFESSORES_MS_HEADER", "X-API-Key"
)
