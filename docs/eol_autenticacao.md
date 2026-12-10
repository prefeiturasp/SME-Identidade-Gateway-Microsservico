# EOL Autenticação

## Objetivo

Disponibilizar a recuperação de senha com o contrato da API EOL legada, utilizando o **MS-Token** para gerenciar as solicitações e enviar o e-mail, e o **Keycloak** para manter a credencial e o histórico de senhas.

## Endpoint `GET /identidade-gateway/api/v1/eol-autenticacao/AutenticarSemSenha/{login}`

```http
GET /identidade-gateway/api/v1/eol-autenticacao/AutenticarSemSenha/1234567 HTTP/1.1
X-API-Key: <chave-do-gateway>
```

O login é um parâmetro de rota de até 20 caracteres. O Gateway remove os espaços das extremidades e consulta o username exato no Keycloak, sem diferenciar maiúsculas de minúsculas.

1. O Gateway consulta uma conta habilitada e obtém o UUID público do atributo `id_coresso`, propagado pelo ETL. Este atributo é utilizado no retorno como usuarioID.
2. O Gateway consulta o cadastro no MS Professores em `GET /api/v1/professores/servidores/buscar-usuario-eol/`. A consulta usa `codigo_rf` com o RF do Keycloak ou o login na ausência do RF. Para candidatos externos, a consulta usa `cpf` com os 11 dígitos do login. Se o nome do EOL estiver preenchido, o Gateway normaliza os espaços e sincroniza o nome no Keycloak quando houver diferença. Se a consulta vier sem nome, o Gateway retorna o nome do Keycloak.
3. Para um login numérico com mais de sete dígitos, o Gateway verifica se a conta tem perfil no sistema `1000` no MS Token. Uma projeção inexistente equivale à ausência de perfis.
4. Sem perfil no sistema `1000`, o Gateway consulta os contratos externos ativos pelo CPF do login, filtrando pelas funções retornadas pela a consulta no endpoint `GET /identidade-token/api/v1/autorizacao-sgp/grupos-funcoes-externas/`. A conta precisa de pelo menos um contrato ativo em uma dessas funções.

O ID nativo do Keycloak identifica a conta na sincronização de nome e na consulta ao MS Token. O campo `status` indica a situação da conta do CoreSSO. O código `1` indica conta ativa e `5` indica senha expirada, representada pela ação obrigatória `UPDATE_PASSWORD` no Keycloak.


```json
{
  "usuarioId": "ff5c4b7d-a42a-4ec5-a100-6aa5e60be3ca",
  "status": 1,
  "nome": "Maria Silva",
  "codigoRf": "1234567"
}
```

| HTTP | Comportamento |
| --- | --- |
| `200` | Conta elegível com UUID do CoreSSO e situação `1` ou `5`. |
| `400` | Login inválido. O corpo contém os erros do campo `login`. |
| `401` | API Key ausente ou inválida (`detail`). Conta inexistente para login que não atende ao critério de externo retorna a string JSON `"Usuário ou senha incorretos."`. Conta desabilitada, candidato externo sem conta ou candidato externo sem perfil no SGP e sem contrato elegível retorna `"Usuário não encontrado."`. |
| `502` | Falha de integração ou `id_coresso` ausente ou inválido. Retorna a mensagem genérica do legado como string JSON. |
| `504` | Tempo de espera excedido na chamada HTTP ao MS Token ou ao MS Professores. Retorna a mensagem genérica do legado como string JSON. |


## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao/Autenticar/`

```http
POST /identidade-gateway/api/v1/eol-autenticacao/Autenticar/ HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/json

{
  "login": "1234567",
  "senha": "<senha-do-usuario>"
}
```

A rota exige a API Key padrão do Gateway, no cabeçalho definido por `API_KEY_HEADER`. Aceita `application/json` e `application/json-patch+json`. Os campos `login` e `senha` são obrigatórios e também podem ser enviados como `Login` e `Senha`. Se as duas grafias de um campo estiverem presentes, a versão em minúsculas tem precedência.

| Campo | Tipo | Validação |
| --- | --- | --- |
| `login` | String | Até 20 caracteres após remover os espaços das extremidades. Deve estar preenchido. |
| `senha` | String | Até 100 caracteres. Deve estar preenchida e é validada com os espaços originais. |

### Autenticação de conta existente

1. O Gateway busca o username exato no Keycloak, ignorando diferenças de capitalização. Uma conta interna desabilitada retorna `status` igual a `4` antes da validação da senha. Uma conta externa ausente ou desabilitada retorna `401`.
2. Para a conta habilitada, o Gateway valida a credencial pelo Direct Grant do Keycloak. Para contas que já têm `UPDATE_PASSWORD`, a validação aceita a resposta de configuração pendente se essa for a única ação obrigatória da conta.
3. Após validar a credencial, o Gateway consulta o cadastro no mesmo endpoint do MS Professores usado na autenticação sem senha. Quando há nome no EOL, normaliza os espaços e sincroniza o nome no Keycloak se houver diferença. Na ausência de nome no EOL, usa o nome do Keycloak.
4. Para o candidato externo, o Gateway consulta o perfil do SGP (sistema `1000`) no MS Token pelo ID nativo do Keycloak. Sem esse perfil, aplica o mesmo filtro de contratos externos ativos da autenticação sem senha. Sem vínculo elegível, retorna `401`.

### Primeiro acesso

Para um login sem conta, o Gateway só tenta o primeiro acesso se o login tiver até sete dígitos de `0` a `9`. A consulta ao MS Professores precisa retornar o RF correspondente, o CPF e o nome. A senha informada precisa corresponder à senha padrão do login.

Com o cadastro e a senha inicial validados, o Gateway cria uma conta habilitada no Keycloak com RF, CPF, nome, UUID de compatibilidade e senha definitiva, sem configurar a ação `UPDATE_PASSWORD`. A resposta do MS Professores não inclui e-mail. O Gateway relê a conta criada antes de responder. Se a criação retornar conflito, busca novamente a conta no Keycloak, valida a senha e reaproveita o cadastro já retornado pelo MS Professores.

### Resposta da autenticação com senha

```json
{
  "usuarioId": "ff5c4b7d-a42a-4ec5-a100-6aa5e60be3ca",
  "status": 0,
  "nome": "Maria Silva",
  "codigoRf": "1234567"
}
```

O campo `usuarioId` contém o UUID do atributo `id_coresso`. O campo `codigoRf` usa o RF cadastrado ou o login quando o RF estiver ausente.

O Gateway gera a senha padrão com o formato `EOL_AUTENTICACAO_SENHA_PADRAO_FORMATO`, que deve conter uma única ocorrência de `{sufixo_login}`. O sufixo contém os últimos quatro caracteres do login, preenchidos com zeros à esquerda quando necessário. Se o formato estiver ausente ou for inválido, o Gateway retorna `400` ao tentar comparar a senha.

| `status` | Situação |
| --- | --- |
| `0` | Autenticação concluída com senha diferente da senha padrão. |
| `1` | Autenticação concluída com a senha padrão, inclusive no primeiro acesso. |
| `4` | Conta interna desabilitada. `usuarioId` contém `00000000-0000-0000-0000-000000000000`, e `nome` e `codigoRf` são `null`. |

| HTTP | Comportamento |
| --- | --- |
| `200` | Retorna o objeto com `usuarioId`, `status`, `nome` e `codigoRf`. |
| `400` | Erros de campos ou da estrutura do corpo em um objeto de validação. JSON malformado retorna um objeto com `detail`. Falhas de integração, timeouts e outras falhas técnicas retornam a string JSON `"Houve um comportamento inesperado do sistema. Por favor, contate a SME."`. |
| `401` | API Key ausente ou inválida em um objeto com `detail`. Senha recusada ou primeiro acesso sem cadastro confirmado retorna a string JSON `"Usuário ou senha incorretos."`. Conta externa ausente, desabilitada ou sem vínculo elegível retorna `"Usuário não encontrado."`. |


## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao/RecuperarSenha/usuario`

```http
POST /identidade-gateway/api/v1/eol-autenticacao/RecuperarSenha/usuario?sistema=1 HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/json

"1234567"
```

O parâmetro `sistema` identifica o sistema para o qual a senha será recuperada. A busca considera o login cadastrado no Keycloak, sem utilizar e-mail ou atributos adicionais como alternativas.

A rota é protegida pela API Key padrão do Gateway (`API_KEY`, no cabeçalho definido por `API_KEY_HEADER`). A adaptação do caminho público legado e da chave `x-api-eol-key` fica a cargo do proxy.

## Fluxo

1. O Gateway valida a requisição e consulta o usuário no Keycloak pelo username exato, sem diferenciar maiúsculas de minúsculas.
2. O Gateway envia o login, o código do sistema, o contexto e os dados normalizados da conta ao MS-Token.
3. O MS-Token valida o sistema e o e-mail, gera um UUID e substitui a solicitação anterior da mesma conta.
4. O MS-Token envia o modelo HTML do legado com nome, login e link para a página de recuperação do sistema.
5. O Gateway retorna o endereço de e-mail de destino como string JSON.

Falhas de comunicação ou de envio do e-mail são retornadas como erros, preservando a distinção entre falha técnica e usuário não encontrado.

## Regras de recuperação

- O código de recuperação tem validade de seis horas.
- Uma nova solicitação substitui a anterior da mesma conta, inclusive quando feita para outro sistema.
- O link utiliza a página de recuperação cadastrada para o sistema, seguida do UUID.
- A consulta de validade não consome o código.
- Após a troca bem-sucedida, o código não pode ser utilizado novamente.

## Respostas

| HTTP | Comportamento |
| --- | --- |
| `200 OK` | E-mail enviado; retorna o endereço de destino como string JSON. |
| `400 Bad Request` | Login ausente, usuário não encontrado, sistema inválido ou não cadastrado, ou e-mail ausente ou inválido. |
| `401 Unauthorized` | API Key do Gateway ausente ou inválida. |
| `502 Bad Gateway` | Falha no envio de e-mail ou na comunicação com os serviços necessários. |
| `504 Gateway Timeout` | Tempo de espera excedido na chamada ao MS-Token. |

### Exemplo de solicitação concluída:

```json
"usuario@exemplo.com"
```

Exemplo de usuário não encontrado (`400`):

```json
"Usuário ou RF não encontrado"
```

## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao/RecuperarSenha/token/validar`

```http
POST /identidade-gateway/api/v1/eol-autenticacao/RecuperarSenha/token/validar HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/json

"eab64661-dc5d-4e09-92d5-1b629ab31530"
```

A rota usa a mesma API Key do Gateway e informa se o código recebido no link ainda pode ser utilizado. A consulta não consome o código e pode ser repetida antes da troca de senha.

A resposta de sucesso é um booleano JSON, sem objeto envolvente.
Essa consulta utiliza somente o MS-Token e não acessa o Keycloak.

| Situação | Resposta |
| --- | --- |
| Código válido e dentro do prazo | `200 true` |
| UUID inexistente, expirado, substituído, reservado para alteração ou já utilizado | `200 false` |
| Corpo que não seja uma string JSON contendo um UUID | `400`, com mensagem de código inválido |
| API Key ausente ou inválida | `401` |
| Falha na consulta ao MS-Token | `502` |
| Tempo de espera excedido na chamada ao MS-Token | `504` |

Uma falha de consulta não é convertida em `false`: esse valor representa uma consulta concluída em que o código não está disponível para uso.

## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao/AlterarSenha`

```http
POST /identidade-gateway/api/v1/eol-autenticacao/AlterarSenha HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/x-www-form-urlencoded

Token=eab64661-dc5d-4e09-92d5-1b629ab31530&Senha=NovaSenha123
```

`Token` identifica a solicitação de recuperação e `Senha` informa a nova credencial. A rota exige a mesma API Key do Gateway e aceita formulário URL encoded ou multipart. Os nomes dos campos não diferenciam maiúsculas de minúsculas.

A variante com barra final, `/identidade-gateway/api/v1/eol-autenticacao/AlterarSenha/`, também é aceita.

O Gateway obtém no MS-Token a identidade vinculada ao código e consulta a conta atual no Keycloak. O MS-Token verifica o prazo, a conta habilitada e as regras de senha, e reserva o uso do código. Somente após essa autorização o Gateway altera a senha no Keycloak e confirma o resultado ao MS-Token. Após sucesso, o código é invalidado e o login é retornado como string JSON.

### Regras da senha

- De 8 a 12 caracteres, sem espaços.
- Pelo menos uma letra maiúscula, uma minúscula e um número ou caractere especial aceito pelo legado (`!@#$-%&/\[]|*()_=+`).
- Senhas padrão de SGP e Plateia são rejeitadas.
- As últimas cinco senhas são rejeitadas pelo histórico do Keycloak.

Uma rejeição pelas regras de senha permite nova tentativa com o mesmo código enquanto ele estiver válido. Se houver falha de comunicação durante a troca e o resultado for incerto, uma nova solicitação de recuperação pode ser necessária.

A reserva impede duas alterações com o mesmo código. Se a confirmação do resultado for perdida, ele permanece bloqueado. A conclusão de uma operação anterior não invalida um link solicitado depois dela.

### Respostas da alteração

| HTTP | Comportamento |
| --- | --- |
| `200 OK` | Senha alterada e código invalidado; retorna o login como string JSON. |
| `400 Bad Request` | Formulário inválido ou campos obrigatórios ausentes. |
| `401 Unauthorized` | API Key ausente ou inválida, código inválido ou expirado, conta indisponível, senha fora do padrão, senha padrão ou presente no histórico. |
| `415 Unsupported Media Type` | Corpo enviado em formato diferente dos formulários aceitos. |
| `502 Bad Gateway` | Falha na comunicação com os serviços ou histórico de senhas não configurado no Keycloak. |
| `504 Gateway Timeout` | Tempo de espera excedido na chamada ao MS-Token. |

Exemplo de alteração concluída:

```json
"1234567"
```

As mensagens de negócio são retornadas como strings JSON. Erros de campos obrigatórios usam um objeto com os nomes dos campos e suas mensagens. Os erros de autenticação seguem o formato padrão do Gateway.

Os endpoints de solicitação e validação também aceitam `application/json-patch+json`, utilizado pelo cliente .NET do SGP.

## Integração de identidade

As consultas ao usuário, a verificação do histórico e a alteração da credencial ficam no Gateway. O MS-Token mantém as solicitações, as regras de senha, as reservas e o envio do e-mail; recebe somente dados normalizados e resultados de operações autenticadas.

O adaptador `apps.provedores.keycloak.ProvedorKeycloak` usa a conexão administrativa já configurada no Gateway. `PROVEDOR_IDENTIDADE` seleciona a implementação e tem essa classe como padrão. Para a recuperação, a busca considera somente o login exato.

O realm precisa ter `passwordHistory(5)` ou superior. O histórico considerado é o existente no Keycloak; senhas anteriores que não foram migradas não participam dessa verificação. Ao preparar a troca, o adaptador remove apenas a ação `UPDATE_PASSWORD`, preservando as demais ações pendentes da conta.


## Endpoint `POST /identidade-gateway/api/v1/eol-autenticacao/externa/`

Disponibiliza a autenticação externa com o contrato de retorno da API EOL legada. O **Keycloak** valida as credenciais e fornece os dados cadastrais e os perfis do sistema; o **MS-Abrangência** fornece os dados funcionais.

```http
POST /identidade-gateway/api/v1/eol-autenticacao/externa/ HTTP/1.1
X-API-Key: <chave-do-gateway>
Content-Type: application/json

{
  "usuario": "1234567",
  "senha": "<senha-do-usuario>",
  "codigoSistema": 42
}
```

### Dados de entrada

| Campo | Tipo | Comportamento |
| --- | --- | --- |
| `usuario` | String | Login informado pelo consumidor. |
| `senha` | String | Credencial validada pelo Keycloak. |
| `codigoSistema` | Inteiro | Identifica o sistema para consultar os perfis. O valor padrão, quando omitido, é `0`, tratado pelo contrato legado como código não informado. |

O serializer valida o tipo e os limites numéricos de `codigoSistema` antes de chamar o serviço. A senha não é devolvida na resposta.

### Fluxo de autenticação externa

1. O Gateway valida a API Key, o formato da requisição e o código do sistema. O código `0` é rejeitado antes de consultar as integrações; um login ausente também interrompe o fluxo.
2. O Gateway consulta o MS-Abrangência em `GET /api/abrangencia/usuarios/{usuario}/dados-funcionais-autenticacao-externa`. A consulta ocorre **antes da validação da senha**, preservando a ordem do legado.
3. O Gateway chama `keycloak_admin.autenticar(usuario, senha)`, que resolve a autenticação por RF e valida a credencial no Keycloak.
4. Se o usuário não existir, a senha for inválida ou a conta estiver desabilitada, a autenticação não é concluída.
5. Para uma conta ativa, o Gateway seleciona o client do sistema, consultando as roles atribuídas ao usuário no Keycloak.
6. O Gateway combina os dados cadastrais, os GUIDs dos grupos CoreSSO e os dados funcionais, devolvendo os dez campos esperados pelo consumidor legado.

### Composição dos dados de retorno

| Campo | Origem e regra | Formato |
| --- | --- | --- |
| `usuarioId` | Atributo `id_coresso` da conta no Keycloak; **não** é o UUID interno do Keycloak (`kc_user_id`). | UUID ou `null` |
| `nome` | Nome disponibilizado pela autenticação do Keycloak, composto pelos nomes e sobrenomes da conta. | String ou `null` |
| `codigoRf` | Valor original informado em `usuario` na requisição. | String |
| `numeroDocumento` | Atributo `cpf` da conta no Keycloak. | String ou `null` |
| `email` | E-mail cadastrado no Keycloak. | String ou `null` |
| `perfis` | GUIDs de grupos CoreSSO obtidos das roles do client associado ao sistema. | Lista de UUIDs ou `[]` |
| `cargos` | Cargos retornados pelo MS-Abrangência. | Lista de `{codigo, nome}` ou `null` |
| `cargosSobrePosto` | Cargos ou funções sobrepostas retornados pelo MS-Abrangência. | Lista de `{codigo, nome}` ou `null` |
| `unidadesLotacao` | Unidades de lotação retornadas pelo MS-Abrangência. | Lista de `{codigo, nomeUnidade}` ou `null` |
| `unidadeExercicio` | Unidade de exercício retornada pelo MS-Abrangência. | Objeto `{codigo, nomeUnidade}` ou `null` |

### Seleção dos perfis CoreSSO

- O Gateway procura clients com `coresso_sis_id` igual ao `codigoSistema` informado e seleciona aquele cujo `clientId` termina com `-<sufixo>`, sem diferenciar maiúsculas e minúsculas.
- O sufixo é lido de `KEYCLOAK_SUFIXO_CLIENT`, quando definido nas configurações Django; na ausência dele, o serviço utiliza `prod`.
- As roles atribuídas ao usuário são consultadas no client selecionado. Se necessário, o Gateway busca os detalhes da role para recuperar seus atributos.
- Somente roles com `coresso_gru_id` válido são incluídas em `perfis`; o valor deve ser um UUID e o atributo `coresso_sis_id` da role deve corresponder ao sistema solicitado.
- Quando não existe client com o código do sistema, ou quando não há roles elegíveis, `perfis` é uma lista vazia.

### Respostas

| HTTP | Comportamento |
| --- | --- |
| `200 OK` | Credenciais válidas e conta ativa; retorna os dez campos do contrato legado, inclusive quando `perfis` é uma lista vazia. |
| `400 Bad Request` | Entrada inválida (por exemplo, `codigoSistema` fora do tipo ou dos limites) ou falha técnica de integração, retornada com mensagem genérica. |
| `401 Unauthorized` | API Key ausente ou inválida, usuário não encontrado, conta autenticada marcada como inativa ou credenciais incorretas. |
| `601` (legado) | `codigoSistema` igual a `0` ou omitido; retorna a mensagem `"Informe o código do sistema."`. |

O status `601` preserva o comportamento da API legada, embora não pertença ao intervalo padronizado de códigos HTTP. Para erros de autenticação de negócio, a API retorna as mensagens como strings JSON: `"Usuário não encontrado."` ou `"Usuário ou senha incorretos."`.

Erros técnicos de consulta ao Keycloak, inconsistência de roles, falhas do MS-Abrangência e outras exceções capturadas pela view retornam `400` com a mensagem genérica:

```json
"Houve um comportamento inesperado do sistema. Por favor, contate a SME."
```

### Exemplo de autenticação concluída

```json
{
  "usuarioId": "11111111-2222-4333-8444-555555555555",
  "nome": "Maria Silva",
  "codigoRf": "1234567",
  "numeroDocumento": "00123456789",
  "email": "maria@exemplo.com",
  "perfis": ["22222222-3333-4444-8555-666666666666"],
  "cargos": [
    {"codigo": 1, "nome": "Professor"}
  ],
  "cargosSobrePosto": [],
  "unidadesLotacao": [
    {"codigo": "123", "nomeUnidade": "EMEF Exemplo"}
  ],
  "unidadeExercicio": null
}
```

O endpoint não modifica usuários, senhas, vínculos ou roles: apenas autentica e consulta os dados necessários para compor a resposta legada.
