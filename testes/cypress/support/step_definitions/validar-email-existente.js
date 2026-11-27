import { When, Then } from "cypress-cucumber-preprocessor/steps";

When("consulto o endpoint de validação de e-mail existente", () => {
  cy.env(["EOL_SGP_CPF", "EOL_SGP_EMAIL"]).then(
    ({ EOL_SGP_CPF: cpf, EOL_SGP_EMAIL: email }) => {
      expect(cpf, "EOL_SGP_CPF deve estar definido em testes/.env")
        .to.be.a("string")
        .and.not.equal("");
      expect(email, "EOL_SGP_EMAIL deve estar definido em testes/.env")
        .to.be.a("string")
        .and.not.equal("");

      cy.chamarEndpointSwagger("validarEmailExistente", {
        cpf,
        email,
        accept: "*/*",
      }).as("response");
    },
  );
});

Then("a resposta deve confirmar que o e-mail existe", () => {
  cy.get("@response").then((response) => {
    expect(response.status).to.eq(200);
    expect(response.body).to.eq(true);
  });
});
