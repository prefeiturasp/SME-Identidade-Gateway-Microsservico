import { When, And } from "cypress-cucumber-preprocessor/steps";

const CHAVE_INVALIDA = "chave-invalida-automacao";

// ========================================
// DADOS DO USUÁRIO
// ========================================

When("realizo consulta de dados do usuário", () => {
  cy.getDadosUsuario().as("response");
});

When("realizo consulta de dados do usuário sem informar a API Key", () => {
  cy.getDadosUsuario({ omitirApiKey: true }).as("response");
});

When("realizo consulta de dados do usuário com API Key inválida", () => {
  cy.getDadosUsuario({ apiKey: CHAVE_INVALIDA }).as("response");
});

When("realizo consulta de dados do usuário sem informar login", () => {
  cy.getDadosUsuario({ login: "" }).as("response");
});

And("o retorno deve conter os dados cadastrais do usuário", () => {
  cy.get("@response").then((response) => {
    if (response.status === 200) {
      cy.env(
        ["USUARIO_KC_USER_ID", "USUARIO_LOGIN", "USUARIO_EMAIL", "USUARIO_RF"],
        { log: false },
      ).then(
        ({
          USUARIO_KC_USER_ID,
          USUARIO_LOGIN,
          USUARIO_EMAIL,
          USUARIO_RF,
        }) => {
          expect(
            response.body.kc_user_id === USUARIO_KC_USER_ID,
            "kc_user_id do retorno igual ao USUARIO_KC_USER_ID",
          ).to.eq(true);
          expect(
            response.body.username === USUARIO_LOGIN,
            "username do retorno igual ao USUARIO_LOGIN",
          ).to.eq(true);
          expect(
            response.body.email === USUARIO_EMAIL,
            "email do retorno igual ao USUARIO_EMAIL",
          ).to.eq(true);
          expect(
            response.body.rf === USUARIO_RF,
            "rf do retorno igual ao USUARIO_RF",
          ).to.eq(true);
        },
      );
    }
  });
});

And("o retorno deve conter o CPF e o nome cadastrados do usuário", () => {
  cy.get("@response").then((response) => {
    if (response.status === 200) {
      cy.env(["USUARIO_CPF", "USUARIO_NOME"], { log: false }).then(
        ({ USUARIO_CPF, USUARIO_NOME }) => {
          expect(
            response.body.cpf === USUARIO_CPF,
            "cpf do retorno igual ao USUARIO_CPF",
          ).to.eq(true);
          expect(
            response.body.nome === USUARIO_NOME,
            "nome do retorno igual ao USUARIO_NOME",
          ).to.eq(true);
          expect(response.body).to.have.property("ativo", true);
        },
      );
    }
  });
});
