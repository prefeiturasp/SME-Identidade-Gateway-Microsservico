Cypress.Commands.add("getSistemasPorLogin", (options = {}) => {
  return cy
    .env(["USUARIO_LOGIN", "API_KEY"])
    .then(({ USUARIO_LOGIN, API_KEY }) => {
      const login = options.login !== undefined ? options.login : USUARIO_LOGIN;

      const headers = {
        accept: "application/json",
      };

      if (!options.omitirApiKey) {
        headers[Cypress.expose("API_KEY_HEADER")] =
          options.apiKey !== undefined ? options.apiKey : API_KEY;
      }

      return cy.request({
        method: "GET",
        url: `${Cypress.expose("API_URL")}/autenticacao/usuarios/${login}/sistemas/`,
        headers,
        failOnStatusCode: false,
      });
    });
});
