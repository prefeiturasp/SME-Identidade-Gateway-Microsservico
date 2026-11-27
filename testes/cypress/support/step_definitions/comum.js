import { Given, Then } from "cypress-cucumber-preprocessor/steps";

// ========================================
// ACESSO API
// ========================================

Given("que possuo acesso à API de autenticação", () => {
  expect(Cypress.expose("API_URL")).to.exist;
  expect(Cypress.expose("API_KEY_HEADER")).to.exist;
  cy.env(["API_KEY", "USUARIO_LOGIN"]).then(({ API_KEY, USUARIO_LOGIN }) => {
    expect(API_KEY).to.exist;
    expect(USUARIO_LOGIN).to.exist;
  });
});

Then("retorna o status {int}", (statusCode) => {
  cy.get("@response").then((response) => {
    expect(response.status).to.eq(statusCode);
  });
});
