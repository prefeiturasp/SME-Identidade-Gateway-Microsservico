// Executa cy.request sem registrar headers/body no log do Cypress, pois eles
// carregam a API Key e a senha. Registra apenas método, rota e status.
// O login do usuário é mascarado na rota (/autenticacao/usuarios/<login>/...);
// rotas fixas como /usuarios/consultar/ não carregam login e são preservadas.
const mascararRota = (url) =>
  String(url)
    .replace(/^https?:\/\/[^/]+/, "")
    .replace(/\/autenticacao\/usuarios\/[^/]+\//, "/autenticacao/usuarios/***/")
    .replace(/\/perfis\/[^/]+\/acesso\//, "/perfis/***/acesso/")
    .replace(/\/eol-autenticacao-sgp\/[^/]+\/ValidarEmailExistente\/[^/]+/, "/eol-autenticacao-sgp/***/ValidarEmailExistente/***")
    .replace(/\?.*$/, "");

export const requestSeguro = (options) => {
  return cy.request({ ...options, log: false }).then((response) => {
    Cypress.log({
      name: "request",
      displayName: options.method,
      message: `${mascararRota(options.url)} -> ${response.status}`,
    });
    return response;
  });
};
