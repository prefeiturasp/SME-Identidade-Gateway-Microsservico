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
