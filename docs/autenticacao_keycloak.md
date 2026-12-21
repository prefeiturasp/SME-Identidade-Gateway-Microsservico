# Autenticação no Keycloak

A comunicação do SME-Identidade-Gateway com o Keycloak é centralizada em
`apps/autenticacao/keycloak_admin.py`, utilizando a biblioteca `python-keycloak`.
O serviço possui dois clients confidenciais no realm definido por
`KEYCLOAK_REALM`: um para operações administrativas via Service Account e
outro para autenticação e gerenciamento de sessões dos usuários.

---

## Responsabilidade dos clients

| Client | Configuração | Responsabilidade |
|---|---|---|
| M2M | `KEYCLOAK_GATEWAY_CLIENT_ID` | Consulta de identidades, gestão de credenciais e leitura de autorizações |
| OIDC | `KEYCLOAK_GATEWAY_OIDC_CLIENT_ID` | Login, emissão de tokens, logout e contexto das ações de credencial |

Ambos utilizam o realm configurado no Gateway, tanto
para autenticação quanto para as operações no Keycloak. Os identificadores
e os secrets são definidos por ambiente.

---

## Autenticação administrativa (M2M)

`obter_admin_keycloak()` instancia `KeycloakAdmin` com as credenciais do
client M2M, utilizando `grant_type=client_credentials`. O realm de emissão
do token (`user_realm_name`) e o realm de destino (`realm_name`) são
`KEYCLOAK_REALM`.

### Fluxo

1. O Gateway instancia o cliente administrativo com seu `client_id` e
   `client_secret`.
2. O SDK solicita um access token ao endpoint
   `/realms/{realm}/protocol/openid-connect/token`, utilizando
   `client_credentials`.
3. O Keycloak emite um token associado à Service Account do Gateway.
4. O SDK utiliza o token nas chamadas à Admin API
   (`/admin/realms/{realm}/...`).
5. O Keycloak autoriza cada operação conforme as permissões efetivas da
   conta de serviço.

### Configuração do client M2M

| Configuração | Valor |
|---|---|
| Client type | OpenID Connect |
| Client authentication | ON |
| Service accounts roles | ON |
| Standard flow | OFF |
| Direct access grants | OFF |
| Implicit flow | OFF |
| Authorization | OFF |

As roles administrativas são atribuídas em **Service account roles**,
selecionando o client interno `realm-management` do realm configurado.

### Permissões administrativas

| Role (`realm-management`) | Responsabilidade |
|---|---|
| `manage-users` | Consultar contas e alterar dados e credenciais dos usuários |
| `view-clients` | Consultar clients, client roles e informações dos sistemas |
| `view-realm` | Consultar a configuração do realm, incluindo a política de senha |
| `view-authorization` | Consultar os recursos de Authorization Services do SGP, conforme a versão do Keycloak |

O conjunto de permissões limita-se às necessidades da aplicação. O Gateway
não necessita de `realm-admin`, `manage-realm`, `manage-clients`,
`create-realm` ou permissões administrativas globais no `master`.

---

## Autenticação de usuários (OIDC)

`obter_openid_keycloak()` instancia `KeycloakOpenID` com as credenciais do
client OIDC do Gateway. O client utiliza Direct Access Grants para
validar as credenciais do usuário no Keycloak.

### Configuração do client OIDC

| Configuração | Valor |
|---|---|
| Client type | OpenID Connect |
| Client authentication | ON |
| Direct access grants | ON |
| Standard flow | OFF |
| Implicit flow | OFF |
| Service accounts roles | OFF |
| Authorization | OFF |
| Full Scope Allowed | ON |
| Permissões administrativas próprias | Nenhuma |

O client scope `roles` é associado como Default. Seus protocol mappers
são responsáveis pelas seguintes claims do access token:

| Protocol mapper | Claim |
|---|---|
| Realm roles | `realm_access.roles` |
| Client roles | `resource_access.${client_id}.roles` |
| Audience resolve | `aud` |

Os scopes padrão `acr`, `basic`, `email`, `profile` e `web-origins`
permanecem associados como Default. O escopo dedicado do client mantém
as configurações específicas do OIDC.

`Full Scope Allowed` permite transportar as roles efetivamente atribuídas
ao usuário nos diferentes sistemas de negócio, conforme os mappers.
Não atribui novas roles à conta. O client não possui Service Account
nem permissões administrativas próprias; as roles do usuário devem ser
controladas no Keycloak.

---

## Configuração

| Variável | Padrão | Descrição |
|---|---|---|
| `KEYCLOAK_URL_SERVIDOR` | `https://localhost:8080/` | URL base do Keycloak |
| `KEYCLOAK_REALM` | `COTIC` | Realm de autenticação e destino |
| `KEYCLOAK_VERIFICAR_SSL` | `true` | Verificação do certificado TLS |
| `KEYCLOAK_SUFIXO_CLIENT` | `prod` | Sufixo dos clients de sistemas de negócio |
| `KEYCLOAK_GATEWAY_CLIENT_ID` | vazio | Identificador do client M2M |
| `KEYCLOAK_GATEWAY_CLIENT_SECRET` | vazio | Secret do client M2M |
| `KEYCLOAK_GATEWAY_OIDC_CLIENT_ID` | vazio | Identificador do client OIDC |
| `KEYCLOAK_GATEWAY_OIDC_CLIENT_SECRET` | vazio | Secret do client OIDC |

Os identificadores e secrets devem ser configurados por ambiente.