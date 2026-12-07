import { requestSeguro } from "./request_seguro";

Cypress.Commands.add("postLogin", (options = {}) => {
  return cy
    .env(["USUARIO_LOGIN", "USUARIO_SENHA", "API_KEY"], { log: false })
    .then(({ USUARIO_LOGIN, USUARIO_SENHA, API_KEY }) => {
      const body = {
        login: options.login !== undefined ? options.login : `${USUARIO_LOGIN}`,
        senha: options.senha !== undefined ? options.senha : `${USUARIO_SENHA}`,
      };

      if (options.omitirSenha) {
        delete body.senha;
      }

      if (options.omitirLogin) {
        delete body.login;
      }

      const headers = {
        accept: "application/json",
        "Content-Type": "application/json",
      };

      if (!options.omitirApiKey) {
        headers[Cypress.expose("API_KEY_HEADER")] =
          options.apiKey !== undefined ? options.apiKey : API_KEY;
      }

      return requestSeguro({
        method: "POST",
        url: `${Cypress.expose("API_URL")}/autenticacao/login/`,
        headers,
        body,
        failOnStatusCode: false,
      });
    });
});

Cypress.Commands.add("postLogout", (refreshToken, options = {}) => {
  return cy.env(["API_KEY"], { log: false }).then(({ API_KEY }) => {
    const body = {};

    if (refreshToken !== undefined) {
      body.refresh_token = refreshToken;
    }

    const headers = {
      accept: "application/json",
      "Content-Type": "application/json",
    };

    if (!options.omitirApiKey) {
      headers[Cypress.expose("API_KEY_HEADER")] =
        options.apiKey !== undefined ? options.apiKey : API_KEY;
    }

    return requestSeguro({
      method: "POST",
      url: `${Cypress.expose("API_URL")}/autenticacao/logout/`,
      headers,
      body,
      failOnStatusCode: false,
    });
  });
});

Cypress.Commands.add("postValidarToken", (token, options = {}) => {
  return cy.env(["API_KEY"], { log: false }).then(({ API_KEY }) => {
    const body = {};

    if (token !== undefined) {
      body.token = token;
    }

    const headers = {
      accept: "application/json",
      "Content-Type": "application/json",
    };

    if (!options.omitirApiKey) {
      headers[Cypress.expose("API_KEY_HEADER")] =
        options.apiKey !== undefined ? options.apiKey : API_KEY;
    }

    return requestSeguro({
      method: "POST",
      url: `${Cypress.expose("API_URL")}/autenticacao/validar-token/`,
      headers,
      body,
      failOnStatusCode: false,
    });
  });
});
