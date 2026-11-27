import { When, Then } from "cypress-cucumber-preprocessor/steps";

When("consulto o endpoint de validação de e-mail existente", () => {
  cy.env(["EOL_SGP_CPF", "EOL_SGP_EMAIL"], { log: false }).then(
    ({ EOL_SGP_CPF: cpf, EOL_SGP_EMAIL: email }) => {
      expect(
        typeof cpf === "string" && cpf !== "",
        "EOL_SGP_CPF deve estar definido em testes/.env",
      ).to.eq(true);
      expect(
        typeof email === "string" && email !== "",
        "EOL_SGP_EMAIL deve estar definido em testes/.env",
      ).to.eq(true);
    },
  );

  // CPF e e-mail são lidos dentro do comando; passá-los como argumento os
  // exibiria no nome do step (log do Cypress e relatório Allure).
  cy.chamarEndpointSwagger("validarEmailExistente", {
    usarDadosEol: true,
    accept: "*/*",
  }).as("response");
});

Then("a resposta deve confirmar que o e-mail existe", () => {
  cy.get("@response").then((response) => {
    expect(response.status).to.eq(200);
    expect(response.body).to.eq(true);
  });
});
