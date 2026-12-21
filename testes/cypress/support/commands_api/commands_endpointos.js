import { requestSeguro } from "./request_seguro";

const baseUrl = () => Cypress.expose("API_URL");

const apiHeaders = (options = {}, apiKey) => {
  const headers = {
    accept: options.accept || "application/json",
    "Content-Type": "application/json",
  };

  if (!options.omitirApiKey) {
    headers[Cypress.expose("API_KEY_HEADER")] =
      options.apiKey !== undefined ? options.apiKey : apiKey;
  }

  return headers;
};

Cypress.Commands.add("chamarEndpointSwagger", (endpoint, options = {}) => {
  return cy
    .env(
      [
        "API_KEY",
        "USUARIO_LOGIN",
        "USUARIO_PERFIL",
        "USUARIO_EMAIL",
        "USUARIO_CPF",
        "EOL_SGP_CPF",
        "EOL_SGP_EMAIL",
      ],
      { log: false },
    )
    .then(
      ({
        API_KEY,
        USUARIO_LOGIN,
        USUARIO_PERFIL,
        USUARIO_EMAIL,
        USUARIO_CPF,
        EOL_SGP_CPF,
        EOL_SGP_EMAIL,
      }) => {
        const login = encodeURIComponent(
          options.login !== undefined ? options.login : USUARIO_LOGIN,
        );
        const perfil = encodeURIComponent(
          options.perfil !== undefined ? options.perfil : USUARIO_PERFIL,
        );
        const email = encodeURIComponent(USUARIO_EMAIL);
        // options.usarDadosEol: usa o CPF/e-mail do EOL/SGP lidos aqui dentro, para
        // que esses valores não apareçam como argumento do comando no log/Allure.
        const cpfValidacaoEmail = encodeURIComponent(
          options.usarDadosEol ? EOL_SGP_CPF : USUARIO_CPF,
        );
        const emailValidacao = encodeURIComponent(
          options.usarDadosEol ? EOL_SGP_EMAIL : USUARIO_EMAIL,
        );
        const requests = {
          alterarEmail: ["POST", "/autenticacao/alterar-email/", {}],
          alterarEmailInvalido: [
            "POST",
            "/autenticacao/alterar-email/",
            { login: "cypress-validacao-invalida", email: "email-invalido" },
          ],
          alterarSenha: ["POST", "/autenticacao/alterar-senha/", {}],
          alterarSenhaVazia: [
            "POST",
            "/autenticacao/alterar-senha/",
            { login: "cypress-validacao-invalida", senha: "" },
          ],
          alterarSenhaSemDados: ["POST", "/autenticacao/alterar-senha/"],
          loginCliente: ["POST", "/autenticacao/cliente/login/", {}],
          validarTokenCliente: [
            "POST",
            "/autenticacao/cliente/validar-token/",
            {},
          ],
          validarTokenClienteVazio: [
            "POST",
            "/autenticacao/cliente/validar-token/",
            { token: "" },
          ],
          login: ["POST", "/autenticacao/login/", {}],
          logout: ["POST", "/autenticacao/logout/", {}],
          logoutNotificacao: ["POST", "/autenticacao/logout-notificacao/", {}],
          dadosUsuario: ["GET", `/autenticacao/usuarios/${login}/dados/`],
          validarToken: ["POST", "/autenticacao/validar-token/", {}],
          perfis: ["GET", `/autenticacao/usuarios/${login}/perfis/`],
          acessoPerfil: [
            "GET",
            `/autenticacao/usuarios/${login}/perfis/${perfil}/acesso/`,
          ],
          sistemas: ["GET", `/autenticacao/usuarios/${login}/sistemas/`],
          health: ["GET", "/health/"],
          schema: ["GET", "/schema/"],
          criarUsuario: ["POST", "/usuarios/", {}],
          criarUsuarioEmailInvalido: [
            "POST",
            "/usuarios/",
            {
              nome: "Usuario Cypress",
              email: "email-invalido",
              rf: "cypress-validacao-invalida",
            },
          ],
          concederAcesso: ["POST", "/usuarios/conceder-acesso/", {}],
          concederAcessoRolesVazias: [
            "POST",
            "/usuarios/conceder-acesso/",
            {
              identificador: "cypress-validacao-invalida",
              sistema: 1,
              roles: [],
            },
          ],
          consultarUsuario: ["GET", `/usuarios/consultar/?email=${email}`],
          validarEmailExistente: [
            "GET",
            `/eol-autenticacao-sgp/${cpfValidacaoEmail}/ValidarEmailExistente/${emailValidacao}`,
          ],
          sincronizarUsuario: ["POST", "/usuarios/sincronizar/", {}],
          sincronizarUsuarioSemIdentificador: [
            "POST",
            "/usuarios/sincronizar/",
            { identificador: "" },
          ],
        };

        const request = requests[endpoint];
        if (!request)
          throw new Error(`Endpoint Swagger desconhecido: ${endpoint}`);

        const [method, path, body] = request;
        return requestSeguro({
          method,
          url: `${baseUrl()}${path}`,
          headers: apiHeaders(options, API_KEY),
          ...(body ? { body } : {}),
          failOnStatusCode: false,
        });
      },
    );
});
