import { Given, Then } from "cypress-cucumber-preprocessor/steps";

// ========================================
// ACESSO API
// ========================================

Given("que possuo acesso à API de autenticação", () => {
  expect(Boolean(Cypress.expose("API_URL")), "API_URL definida").to.eq(true);
  expect(
    Boolean(Cypress.expose("API_KEY_HEADER")),
    "API_KEY_HEADER definido",
  ).to.eq(true);

  cy.env(["API_KEY", "USUARIO_LOGIN"], { log: false }).then(
    ({ API_KEY, USUARIO_LOGIN }) => {
      expect(Boolean(API_KEY), "API_KEY definida").to.eq(true);
      expect(Boolean(USUARIO_LOGIN), "USUARIO_LOGIN definido").to.eq(true);
    },
  );
});

Then("retorna o status {int}", (statusCode) => {
  cy.get("@response").then((response) => {
    expect(response.status).to.eq(statusCode);
  });
});
