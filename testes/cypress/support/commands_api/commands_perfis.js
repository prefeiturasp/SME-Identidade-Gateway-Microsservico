import { requestSeguro } from "./request_seguro";

Cypress.Commands.add("getPerfisPorLogin", (options = {}) => {
  return cy
    .env(["USUARIO_LOGIN", "API_KEY"], { log: false })
    .then(({ USUARIO_LOGIN, API_KEY }) => {
      const login = options.login !== undefined ? options.login : USUARIO_LOGIN;

      const headers = {
        accept: "application/json",
      };

      if (!options.omitirApiKey) {
        headers[Cypress.expose("API_KEY_HEADER")] =
          options.apiKey !== undefined ? options.apiKey : API_KEY;
      }

      return requestSeguro({
        method: "GET",
        url: `${Cypress.expose("API_URL")}/autenticacao/usuarios/${login}/perfis/`,
        headers,
        failOnStatusCode: false,
      });
    });
});

Cypress.Commands.add("getDadosAcesso", (options = {}) => {
  return cy
    .env(["USUARIO_LOGIN", "USUARIO_PERFIL", "API_KEY"], { log: false })
    .then(({ USUARIO_LOGIN, USUARIO_PERFIL, API_KEY }) => {
      const login = options.login !== undefined ? options.login : USUARIO_LOGIN;
      const perfil =
        options.perfil !== undefined ? options.perfil : USUARIO_PERFIL;

      const headers = {
        accept: "application/json",
      };

      if (!options.omitirApiKey) {
        headers[Cypress.expose("API_KEY_HEADER")] =
          options.apiKey !== undefined ? options.apiKey : API_KEY;
      }

      return requestSeguro({
        method: "GET",
        url: `${Cypress.expose("API_URL")}/autenticacao/usuarios/${login}/perfis/${perfil}/acesso/`,
        headers,
        failOnStatusCode: false,
      });
    });
});
