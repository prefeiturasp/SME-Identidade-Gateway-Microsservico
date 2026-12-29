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

## Endpoint `GET /identidade-gateway/api/v1/eol-autenticacao-sgp/CarregarDadosAcesso/usuarios/{login}/perfis/{perfil}`

Consulta os dados de acesso do usuário para o perfil informado,
preservando o contrato legado de autenticação do SGP.

### Parâmetros da consulta de dados de acesso

| Parâmetro | Local | Tipo | Obrigatório | Descrição |
|---|---|---|---|---|
| `login` | Path | Texto | Sim | Login do usuário principal. |
| `perfil` | Path | UUID | Sim | GUID original do perfil no CoreSSO. |
| `loginAdm` | Query | Texto | Não | Login do administrador de suporte. |
| `nomeAdm` | Query | Texto | Não | Nome do administrador de suporte. |

### Regras dos dados administrativos

Quando `loginAdm` não for informado, os dados administrativos
são ignorados.

Quando somente `loginAdm` for informado, o Gateway consulta
a conta administrativa no provedor de identidade para recuperar
seu nome. A conta consultada deve existir e estar habilitada.

Quando `loginAdm` e `nomeAdm` forem informados, os valores
são encaminhados diretamente ao MS-Token, sem consulta
adicional do administrador.

O administrador não altera a identidade, o perfil ou as
permissões do usuário principal.

As informações administrativas são disponibilizadas somente
nas claims `login_adm_suporte` e `nome_adm_suporte` do JWT.

### Integração com o MS-Token

O Gateway realiza uma única chamada ao endpoint:

`POST /identidade-token/api/v1/token/sgp/`

Os dados enviados são:

| Campo | Origem |
|---|---|
| `id_conta` | Identificador da conta consultada. |
| `login` | Login recebido na requisição. |
| `nome` | Nome retornado pelo provedor de identidade. |
| `rf` | Login cadastrado da conta no provedor de identidade, conforme o contrato legado. |
| `perfil` | GUID solicitado. |
| `acessos` | Concessões retornadas pelo provedor de autorização. |
| `login_adm` | Login administrativo, quando informado. |
| `nome_adm` | Nome administrativo informado ou consultado. |

A claim `rf` utiliza o login cadastrado da conta no provedor
de identidade, reproduzindo a consulta legada que atribui
`usu_login` ao campo `CodigoRf`.

Dessa forma, o valor pode representar um RF, CPF ou outro
identificador utilizado como login no cadastro de origem.

O MS-Token confirma a identidade no Gateway, traduz as
concessões para os códigos de permissão legados e emite
o JWT assinado utilizando HS256, com validade de 180 minutos.

A confirmação utiliza o endpoint interno existente:

`POST /identidade-gateway/api/v1/eol-autenticacao/conta/validar/`

A tradução utiliza o catálogo de permissões do SGP
sincronizado pelo ETL.

O Gateway não gera o JWT nem traduz as permissões localmente.

### Regras de autorização do perfil

São consultadas as concessões do perfil informado,
considerando o sistema 1000.

A tradução das permissões considera os módulos raiz e
as ações elegíveis no contrato legado.

Quando não houver acessos elegíveis, a emissão é recusada
e o Gateway retorna HTTP 400.

Quando existirem acessos elegíveis sem correspondência
no catálogo, o JWT é emitido com a lista de permissões
vazia e sem a claim `roles`.

### Respostas da consulta de dados de acesso

| HTTP | Comportamento |
|---|---|
| `200 OK` | JWT emitido, com expiração e lista de permissões. |
| `204 No Content` | Serviço sem retorno de dados de acesso. |
| `400 Bad Request` | Parâmetros inválidos, conta não elegível, ausência de acessos elegíveis ou falha técnica. |
| `401 Unauthorized` | API Key ausente ou inválida. |

Exemplo de resposta de sucesso:

```json
{
  "token": "<jwt-assinado>",
  "dataExpiracaoToken": "2026-12-16T18:00:00Z",
  "permissoes": [101, 104]
}
```

As permissões são representadas por códigos inteiros.
A data de expiração é retornada em UTC.

O HTTP 204 é preservado como parte do contrato de
compatibilidade quando o serviço não retornar dados.
Não representa uma conta inexistente ou um perfil
sem acessos elegíveis.

Falhas na consulta de identidade, autorização ou emissão
do JWT retornam HTTP 400 com a mensagem JSON do contrato
de compatibilidade:

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```

Parâmetros inválidos são tratados pela camada de validação
do Gateway.

## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao-sgp/AlterarEmail`

### Objetivo da alteração de e-mail

A operação utiliza o usuário informado para localizar a conta no Keycloak
e atualizar seu endereço de e-mail, independentemente da situação
cadastral do usuário.

### Contrato de entrada da alteração de e-mail

A requisição deve ser autenticada pela API Key do Gateway, utilizando
o header definido pela configuração `API_KEY_HEADER`.

Os parâmetros devem ser enviados por formulário, utilizando um dos
seguintes tipos de conteúdo:

- `application/x-www-form-urlencoded`
- `multipart/form-data`

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `Usuario` | String | Sim | Login cadastrado do usuário no provedor de identidade. |
| `Email` | String | Sim | Novo endereço de e-mail a ser associado à conta. |

### Fluxo da alteração de e-mail

1. Autenticar a requisição pela API Key do Gateway.
2. Validar os parâmetros obrigatórios do formulário.
3. Obter o provedor de identidade configurado.
4. Consultar a conta pelo login informado.
5. Caso a conta exista, atualizar o endereço de e-mail no Keycloak.
6. Retornar o resultado da operação.

### Contrato de saída da alteração de e-mail

A operação não retorna dados cadastrais do usuário.

| HTTP | Descrição |
|---|---|
| `200 OK` | Solicitação concluída com sucesso, sem corpo de resposta. |
| `400 Bad Request` | Parâmetros obrigatórios inválidos ou falha na operação. |
| `401 Unauthorized` | API Key ausente ou inválida. |

#### Exemplo de sucesso na alteração

```http
HTTP/1.1 200 OK
```

#### Exemplo de ausência do usuário no formulário

HTTP `400 Bad Request`

```json
{
  "Usuario": [
    "É necessario informar o usuário"
  ]
}
```

#### Exemplo de ausência do e-mail no formulário

HTTP `400 Bad Request`

```json
{
  "Email": [
    "É necessario informar o novo e-mail"
  ]
}
```

#### Exemplo de falha na alteração

HTTP `400 Bad Request`

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```

## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao-sgp/UsuarioExisteCoreSSO`

O endpoint realiza exclusivamente uma consulta de existência no
Keycloak, sem alterar dados cadastrais, credenciais ou permissões
do usuário.

### Contrato de entrada da consulta de existência

A requisição deve ser autenticada pela API Key do Gateway, utilizando
o header definido pela configuração `API_KEY_HEADER`.

O parâmetro deve ser enviado por formulário, utilizando um dos
seguintes tipos de conteúdo:

- `application/x-www-form-urlencoded`
- `multipart/form-data`

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `usuario` | String | Sim | Login cadastrado do usuário no provedor de identidade. |

Exemplo de requisição:

```http
POST /identidade-gateway/api/v1/eol-autenticacao-sgp/UsuarioExisteCoreSSO HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/x-www-form-urlencoded

usuario=1234567
```

### Fluxo da consulta de existência

1. Autenticar a requisição pela API Key do Gateway.
2. Validar o login informado.
3. Obter o provedor de identidade configurado.
4. Consultar a conta pelo login no Keycloak.
5. Retornar HTTP 200 quando a conta for encontrada.
6. Retornar HTTP 404 quando a conta não for encontrada.

### Contrato de saída da consulta de existência

O resultado da consulta é representado exclusivamente pelo código
de status HTTP quando a operação é concluída.

| HTTP | Descrição |
|---|---|
| `200 OK` | Usuário encontrado, sem corpo de resposta. |
| `400 Bad Request` | Login inválido ou falha na consulta. |
| `401 Unauthorized` | API Key ausente ou inválida. |
| `404 Not Found` | Usuário não encontrado, sem corpo de resposta. |

#### Exemplo de usuário encontrado

```http
HTTP/1.1 200 OK
```

#### Exemplo de usuário não encontrado

```http
HTTP/1.1 404 Not Found
```

#### Exemplo de login não informado

HTTP `400 Bad Request`

```json
"O usuário é obrigatorio"
```

#### Exemplo de falha na consulta de existência

HTTP `400 Bad Request`

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```

## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao-sgp/ReiniciarSenha`

O endpoint valida a existência do usuário no keycloak, ativa o usuário se estiver desativado 
e realiza o reinicialização da senha. Caso o usuário não esteja na base do keycloak, é realizado 
um consulta no endpoint `buscar-usuario-eol` no `MS-Professores` para buscar os 
dados caso exista e assim ser criado um novo usuário (primeiro acesso). Nos dois casos será 
utilizando a senha padrão do legado.

### Contrato de entrada da reinicialização de senha

A requisição deve ser autenticada pela API Key do Gateway, utilizando
o header definido pela configuração `API_KEY_HEADER`.

O parâmetro deve ser enviado por formulário, utilizando um dos
seguintes tipos de conteúdo:

- `application/x-www-form-urlencoded`
- `multipart/form-data`

| Parâmetro | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `login` | String | Sim | Login cadastrado do usuário no provedor de identidade. |

Exemplo de requisição:

```http
POST /identidade-gateway/api/v1/eol-autenticacao-sgp/ReiniciarSenha HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/x-www-form-urlencoded

login=1234567
```

### Fluxo da reinicialização de senha

1. Autenticar a requisição pela API Key do Gateway.
2. Validar o login informado.
3. Obter o provedor de identidade configurado.
4. Consultar a conta pelo login no Keycloak.
5. Se existir, verifica se está desativado, se sim, ativa.
6. E reinicia a senha no padrão legado.
7. Caso não exista, busca os dados via endpoint `buscar-usuario-eol`
no `MS-Professores`, caso exista, cria um usuário de primeiro acesso
com a senha no padrão legado.
8. Retornar HTTP 200 com o `codigoRf=null`, caso o login seja `cpf` e 
retorna com valor quando o login é com `rf`.
9. Retornar HTTP 400 com mensagem.

### Contrato de saída da reinicialização de senha

O resultado da consulta é representado exclusivamente pelo código
de status HTTP quando a operação é concluída.

| HTTP | Descrição |
|---|---|
| `200 OK` | Usuário encontrado, com o `codigoRf` com resultado quando `login` é um rf. |
| `400 Bad Request` | Login inválido ou falha na consulta. |
| `401 Unauthorized` | API Key ausente ou inválida. |

#### Exemplo de operação realizada com sucesso e com login sendo RF

```http
HTTP/1.1 200 OK
```

```json
{
  "codigoRf": 1234567
}
```

#### Exemplo de operação realizada com sucesso e com login sendo CPF

```http
HTTP/1.1 200 OK
```

```json
{
  "codigoRf": null
}
```

#### Exemplo de usuário não encontrado na reinicialização de senha

```http
HTTP/1.1 400 Bad Request
```

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```

#### Exemplo de login não informado na reinicialização de senha

```http
HTTP/1.1 400 Bad Request
```

```json
"Login obrigatório"
```

#### Exemplo de falha durante o processo de reiniciar senha

```http
HTTP/1.1 400 Bad Request
```

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```
## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao-sgp/AtribuirPerfilCJ`

Disponibiliza a atribuição do perfil Professor CJ ao usuário identificado
pelo UUID do CoreSSO. A atribuição é realizada diretamente no Keycloak,
no client correspondente ao sistema SGP.

### Requisição de atribuição do perfil CJ

```http
POST /identidade-gateway/api/v1/eol-autenticacao-sgp/AtribuirPerfilCJ HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/json

"996268ee-39e3-e199-a791-00155d02e799"
```

O corpo da requisição deve conter uma string JSON representando o UUID
original do usuário no CoreSSO, disponibilizado no atributo `id_coresso`
da conta no Keycloak.

O identificador pode ser informado em maiúsculas ou minúsculas.

A rota é protegida pela API Key padrão do Gateway.

### Respostas da atribuição do perfil CJ

| HTTP | Comportamento |
| --- | --- |
| `200 OK` | Perfil atribuído ou previamente vinculado ao usuário. Resposta sem corpo. |
| `400 Bad Request` | Identificador não informado, inválido, zerado ou inexistente. Também contempla falhas na consulta ou na atribuição do perfil. |
| `401 Unauthorized` | API Key ausente ou inválida. |
| `415 Unsupported Media Type` | Tipo de conteúdo não suportado. |

#### Identificador obrigatório

Quando o identificador estiver vazio ou contiver somente espaços,
o endpoint retorna HTTP `400` com a seguinte mensagem:

```json
"È obrigatorio informar o id do usuário"
```

#### Identificador zerado ou usuário inexistente

Quando o identificador for um UUID zerado ou a conta não for
encontrada, o endpoint retorna HTTP `400`:

```json
"Houve um problema na conexão com o banco do EOL. Por favor, contate a SME."
```

#### Identificador inválido ou falha na atribuição

Quando o identificador possuir formato inválido ou ocorrer uma falha
durante a operação, o endpoint retorna HTTP `400`:

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```

Requisições com JSON malformado recebem o tratamento padrão de
validação do Gateway.

## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao-sgp/RemoverPerfilCJ`

Disponibiliza a remoção do perfil Professor CJ da conta identificada
pelo UUID do CoreSSO. A operação remove exclusivamente o vínculo
do usuário com a client role correspondente ao perfil no Keycloak.

### Requisição de remoção do perfil CJ

```http
POST /identidade-gateway/api/v1/eol-autenticacao-sgp/RemoverPerfilCJ HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/json

"996268ee-39e3-e199-a791-00155d02e799"
```

O corpo da requisição deve conter uma string JSON representando
o UUID original do usuário no CoreSSO, disponibilizado no
atributo `id_coresso` da conta no Keycloak.

O identificador pode ser informado em maiúsculas ou minúsculas.

A rota é protegida pela API Key padrão do Gateway.

### Respostas da remoção do perfil CJ

| HTTP | Comportamento |
| --- | --- |
| `200 OK` | Perfil removido, perfil não vinculado, usuário inexistente ou UUID zerado. Resposta sem corpo. |
| `400 Bad Request` | Identificador não informado, inválido ou falha durante a consulta ou remoção do perfil. |
| `401 Unauthorized` | API Key ausente ou inválida. |
| `415 Unsupported Media Type` | Tipo de conteúdo não suportado. |

#### Identificador obrigatório na remoção

Quando o identificador estiver vazio ou contiver somente espaços,
o endpoint retorna HTTP `400`:

```json
"È obrigatorio informar o id do usuário"
```

#### Identificador inválido ou falha na remoção

Quando o identificador possuir formato inválido ou ocorrer uma
falha durante a operação, o endpoint retorna HTTP `400`:

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```

Requisições com JSON malformado recebem o tratamento padrão
de validação do Gateway.

## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao-sgp/AlterarSenha`

Define uma nova senha permanente para uma conta ativa no Keycloak. A
operação consulta e atualiza a conta no provedor de identidade sem
consultar os microsserviços do EOL.

### Contrato de entrada da alteração de senha

A requisição deve ser autenticada pela API Key do Gateway, utilizando
o header definido pela configuração `API_KEY_HEADER`. Envie os campos abaixo no corpo como
`application/x-www-form-urlencoded`.

| Campo | Tipo | Obrigatório | Descrição |
| --- | --- | --- | --- |
| `login` | String | Sim | Login cadastrado no Provedor, normalmente RF ou CPF. Até 20 caracteres. Os espaços nas extremidades são removidos. |
| `senha` | String | Sim | Nova senha definitiva com até 100 caracteres. Os espaços são preservados. |

```http
POST /identidade-gateway/api/v1/eol-autenticacao-sgp/AlterarSenha HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/x-www-form-urlencoded
Accept: application/json

login=1234567&senha=Exemplo%2B2026%21
```

### Regras da alteração de senha

1. O Gateway busca o login no Provedor e exige que a conta esteja ativa.
2. O serviço rejeita a senha padrão definida, antes de gravar a nova credencial.
3. O Provedor verifica o histórico e as demais políticas do realm ao
   aplicar a senha definitiva.

### Contrato de saída da alteração de senha

| HTTP | Condição | Corpo |
| --- | --- | --- |
| `200 OK` | Senha alterada. | Vazio. |
| `400 Bad Request` | Campo obrigatório ausente, vazio ou acima do limite. | Objeto JSON com uma lista de mensagens por campo inválido. |
| `400 Bad Request` | Falha técnica, inclusive timeout. | `"Houve um comportamento inesperado do sistema. Por favor, contate a SME."` |
| `401 Unauthorized` | API Key ausente ou inválida. | Objeto JSON com o campo `detail`. |
| `401 Unauthorized` | Conta ausente ou inativa. | `"Usuário ou senha incorretos."` |
| `401 Unauthorized` | Nova senha igual à senha padrão. | `"A nova senha não pode ser uma senha padrão"` |
| `401 Unauthorized` | Nova senha recusada pelo histórico. | `"A nova senha não pode ser uma das ultimas 5 anteriores"` |
| `401 Unauthorized` | Nova senha recusada por outra política do realm. | `"A nova senha não atende a política de segurança."` |

## Endpoint `GET /identidade-gateway/api/v1/eol-autenticacao-sgp/{login}/obter/resumo`

Consulta o resumo cadastral pelo login e cria a conta no Provedor quando
há um vínculo elegível no MS Professores. Informe `login` na rota e envie
a API Key do Gateway no cabeçalho definido em `API_KEY_HEADER`, cujo
valor padrão é `X-API-Key`.

```http
GET /identidade-gateway/api/v1/eol-autenticacao-sgp/0012345/obter/resumo HTTP/1.1
X-API-Key: <chave-do-gateway>
```

### Fluxo da consulta de resumo

1. Buscar a conta pelo login cadastrado no Provedor. Se encontrada,
   devolve o resumo da conta, inclusive quando ela estiver inativa.

2. Se a conta estiver ausente, consulta os dados de vínculos no
   MS Professores. Um login composto apenas por dígitos decimais e com
   mais de sete caracteres segue para a consulta por CPF. Os demais
   seguem por RF.

   | Identificador | Consulta no MS Professores |
   | --- | --- |
   | RF | `GET /api/v1/professores/servidores/resumo/?codigo_rf={login}` |
   | CPF | `GET /api/v1/funcionarios/resumo/?cpf={login}` |

3. Selecionar o primeiro vínculo com tipo de escola `0`, `1`, `2`, `3`,
   `4`, `11`, `12`, `16`, `17`, `20`, `28`, `31`, `32` ou `33`. Um tipo
   nulo é tratado como `0`. Se o CPF do primeiro vínculo estiver vazio,
   usar o primeiro vínculo de tipo `2` ou `17`. A consulta por CPF pode
   incluir contratos encerrados disponíveis no MS Professores.

4. Se o vínculo selecionado tiver nome e CPF, criar a conta no Provedor
   sem senha inicial. Para criar por RF, armazenar também o RF cadastral.
   Para uma conta sem RF, esse fluxo usa o CPF cadastrado se ele coincidir
   com o login.

### Respostas da consulta de resumo

| HTTP | Comportamento |
| --- | --- |
| `200 OK` | Retorna o resumo da conta encontrada ou criada. |
| `204 No Content` | Conta ausente e nenhum vínculo elegível com CPF. A resposta tem corpo vazio. |
| `400 Bad Request` | Login inválido, falha na integração, dados inconsistentes ou conflito na criação da conta. |
| `401 Unauthorized` | API Key do Gateway ausente ou inválida. |

O campo `id` contém o UUID de compatibilidade com o CoreSSO. Para uma
conta existente, `login`, `nome` e `numeroDocumento` vêm do Provedor.
Para uma conta nova, o login vem da rota e o
nome e o número do documento vêm do vínculo selecionado.

```json
{
  "id": "aaaaaaaa-0000-0000-0000-000000000001",
  "nome": "Maria Silva",
  "numeroDocumento": "00123456789",
  "login": "0012345"
}
```

Em caso de `400`, o corpo contém a mensagem genérica como string JSON.

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```
