# EOL Autenticação SGP

## Objetivo

Disponibilizar os endpoints de autenticação SGP preservando os contratos da API EOL legada.

## Endpoint `GET /identidade-gateway/api/v1/eol-autenticacao-sgp/{login}/dados/`

```http
GET /identidade-gateway/api/v1/eol-autenticacao-sgp/{login}/dados/ HTTP/1.1
X-API-Key: <chave-do-gateway>

```

O parâmetro `login` identifica o usuário consultado. A rota é protegida pela API Key padrão do Gateway, sem exigir a chave legada.

## Fluxo

1. Consultar o usuário no Keycloak usando `keycloak_admin.obter_dados_usuario(login)`.
2. Se o usuário existir e `ativo` for `True`, compor o retorno cadastral, sem consultar a Abrangência.
3. Se o usuário estiver inativo ou não for encontrado, consultar `GET /api/abrangencia/usuarios/{login}/dre-vigente`.
4. Se houver DRE vigente, retornar somente `dreCodigo` preenchido entre os campos cadastrais.
5. Se não houver usuário elegível nem DRE vigente, retornar `204 No Content` sem corpo.

Falhas técnicas do Keycloak ou do MS-Abrangência **não** são interpretadas como usuário inexistente.

## Regras de composição

- `cpf`: atributo `cpf` do usuário no Keycloak.
- `nome`: nome disponibilizado pelo Keycloak.
- `codigoRf`: login original, quando compatível com `int.TryParse` (`Int32`) do Legado; caso contrário, `null`.
- `email`: e-mail do Keycloak, retornado somente quando válido; caso contrário, `null`.
- `emailValido`: resultado booleano da validação do e-mail.
- `dreCodigo`: `null` quando há usuário ativo; preenchido apenas na consulta alternativa ao MS-Abrangência.

Um usuário encontrado, ativo e com algum campo cadastral vazio continua no fluxo de dados cadastrais, sem consultar a DRE.

## Respostas

| HTTP | Comportamento |
| --- | --- |
| `200 OK` | Usuário ativo encontrado no Keycloak: retorna dados cadastrais; ou DRE vigente encontrada na consulta alternativa. |
| `204 No Content` | Usuário inexistente ou inativo no Keycloak e sem DRE vigente; resposta sem corpo. |
| `400 Bad Request` | Falha técnica na consulta ao Keycloak ou ao MS-Abrangência; mensagem genérica do contrato de compatibilidade. |
| `401 Unauthorized` | API Key do Gateway ausente ou inválida. |

### Exemplo usuário ativo no Keycloak:

```json
{
  "cpf": "00123456789",
  "nome": "USUARIO TESTE",
  "codigoRf": "7210418",
  "email": "usuario@exemplo.com",
  "dreCodigo": null,
  "emailValido": true
}
```

Exemplo com apenas a DRE vigente:

```json
{
  "cpf": null,
  "nome": null,
  "codigoRf": null,
  "email": null,
  "dreCodigo": "108600",
  "emailValido": false
}
```

O aplicativo `eol_autenticacao_sgp` é uma camada de compatibilidade temporária e poderá ser removido após a migração dos consumidores.

## Endpoint `GET /identidade-gateway/api/v1/eol-autenticacao-sgp/{login}/ValidarEmailExistente/{email}`

A rota usa o prefixo configurado para o app SGP e não possui barra final.
O gateway exige sua API Key habitual (`API_KEY`, no header definido por
`API_KEY_HEADER`). A adaptação do caminho público legado e da chave
`x-api-eol-key` fica a cargo do proxy.

`login` informa o RF ou CPF do usuário a excluir da busca; `email` deve ser um
endereço válido e completo. O gateway remove espaços externos e consulta o
Keycloak, preservando a caixa do e-mail. A resolução do login reutiliza a busca
existente por username(RF, CPF).

A verificação considera todas as contas do realm configurado, inclusive
inativas e com e-mail não verificado. A conta identificada pelo login é excluída
por seu ID, independentemente do username cadastrado.

A resposta de sucesso é um booleano JSON, sem objeto envolvente.

| Situação | Resposta |
|---|---|
| E-mail livre ou associado somente à própria conta | `200 false` |
| E-mail associado a qualquer outra conta | `200 true` |
| Parâmetros inválidos | `400`, com erros por campo |
| API Key ausente ou inválida | `401` |
| Login não encontrado no Keycloak | `404`, com campo `erro` |
| Falha na consulta ao Keycloak | `502`, com erro genérico |

Uma falha de consulta não é convertida em `false`: esse valor representa uma
consulta concluída sem outra conta associada ao e-mail.

## Endpoint `GET /identidade-gateway/api/v1/eol-autenticacao-sgp/CarregarPermissoesPorPerfil/{perfil}`

```http
GET /identidade-gateway/api/v1/eol-autenticacao-sgp/CarregarPermissoesPorPerfil/aaaaaaaa-0000-0000-0000-000000000001 HTTP/1.1
X-API-Key: <chave-do-gateway>
```

O parâmetro `perfil` é o GUID original do grupo no CoreSSO. A consulta
retorna os códigos de permissão do SGP, sem exigir login ou token de usuário.
A rota utiliza a mesma API Key dos demais endpoints do Gateway.

### Fluxo da consulta de permissões

1. Validar o GUID do perfil.
2. Consultar os recursos e as ações concedidas ao perfil no provedor de autorização.
3. Encaminhar esses acessos ao MS-Token para aplicar as equivalências legadas.
4. Retornar a lista de códigos ou `204` quando não houver permissões.

Os códigos correspondem aos IDs de `public.modulos`, no EOL DB APOIO.
O ETL provisiona as concessões do CoreSSO na autorização nativa do Keycloak:
módulos como resources, ações como scopes e perfis como client roles,
associadas por policies e permissions. O sistema 1000 identifica o SGP.
As concessões respeitam a visão do grupo e seu estado ativo. O Gateway
valida as policies e encaminha os recursos, seus atributos e os nomes
das ações, sem convertê-los em módulos ou ações numéricas.

O MS-Token relaciona os atributos de origem aos módulos legados, considera
somente módulos raiz, converte as ações para os valores do contrato SGP
e retorna os códigos correspondentes no catálogo.

A integração usa `POST /identidade-token/api/v1/autorizacao-sgp/permissoes/traduzir/`.

A consulta administrativa lê as concessões do perfil solicitado, sem avaliar
ou combinar as roles de uma conta. O MS-Token mantém somente o catálogo
de códigos do EOL DB APOIO e as equivalências legadas, sem acesso ao provedor.

Durante uma carga incompleta, a consulta retorna `502`. O adaptador também
rejeita concessões com políticas adicionais ou contextuais, que não podem
ser traduzidas diretamente para esse contrato. A implementação utiliza as
APIs nativas do Keycloak, sem extensão.

### Respostas da consulta de permissões

| HTTP | Comportamento |
| --- | --- |
| `200` | Lista JSON de códigos inteiros, sem envelope. |
| `204` | Perfil não carregado ou sem permissões; resposta sem corpo. |
| `400` | GUID inválido. |
| `401` | API Key ausente ou inválida. |
| `502` | Falha na consulta, carga incompleta ou configuração incompatível. |
| `504` | Tempo de espera excedido. |

Exemplo de sucesso:

```json
[101, 104, 112]
```

Uma falha técnica é retornada como erro, preservando a distinção entre
indisponibilidade e perfil sem permissões. A adaptação do caminho legado
`/api/AutenticacaoSgp/CarregarPermissoesPorPerfil/{perfil}` fica no Ingress/proxy.
