# EOL Autenticação Sondagem

## Endpoint `GET /identidade-gateway/api/v1/eol-autenticacao-sondagem/dados-acesso/usuario/{login}/perfil/{perfil}`

Consulta os dados de acesso ao Sondagem para o usuário e o perfil informados.
A rota termina no valor de `perfil`, sem barra final. A requisição exige a API
Key do Gateway no cabeçalho definido por `API_KEY_HEADER` (`X-API-Key` por padrão).

| Parâmetro obrigatório no caminho | Tipo | Descrição |
|---|---|---|
| `login` | Texto | Nome de usuário cadastrado no Keycloak. |
| `perfil` | UUID | Identificador do perfil consultado. |

```http
GET /identidade-gateway/api/v1/eol-autenticacao-sondagem/dados-acesso/usuario/usuario-exemplo/perfil/aaaaaaaa-0000-0000-0000-000000000001 HTTP/1.1
X-API-Key: <chave-do-gateway>
```

Em caso de sucesso (`200 OK`), a resposta JSON contém `token`,
`dataExpiracaoToken` em UTC e `permissoes`, uma lista de códigos inteiros.

O gateway consulta a conta e as concessões do perfil e envia um único
`POST /identidade-token/api/v1/token/sondagem/` com `id_conta`, `login`,
`nome`, `rf`, `perfil` e `acessos`. O ms-token confirma a conta no
gateway, traduz os acessos e assina o JWT com validade de três horas.

## Confirmação da conta

`POST /identidade-gateway/api/v1/eol-autenticacao/conta/validar/` recebe
`id_conta` e `login` e usa a API key padrão do gateway. Responde com
`{"valida": true}` quando o login corresponde à mesma conta ativa no
provedor de identidade. Conta ausente, inativa ou com outro ID resulta em
`{"valida": false}`. Falha do provedor retorna HTTP 503.

Na implantação, disponibilize a confirmação de conta antes de ativar a
emissão no ms-token e migrar a chamada do gateway. A consulta é síncrona.
Em ambientes de alta concorrência, direcione a URL de retorno para
instâncias do gateway com capacidade reservada para a confirmação.
