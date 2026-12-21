import { When, And, Then } from "cypress-cucumber-preprocessor/steps";
const CHAVE_INVALIDA = "chave-invalida-automacao";

// ========================================

When("realizo login com credenciais válidas", () => {
  cy.postLogin().as("response");
});

When("realizo login com senha inválida", () => {
  cy.env(["USUARIO_SENHA_INVALIDA"], { log: false }).then(
    ({ USUARIO_SENHA_INVALIDA }) => {
      cy.postLogin({ senha: USUARIO_SENHA_INVALIDA }).as("response");
    },
  );
});

When("realizo login sem informar a senha", () => {
  cy.postLogin({ omitirSenha: true }).as("response");
});

When("realizo login sem informar o login", () => {
  cy.postLogin({ omitirLogin: true }).as("response");
});

When("realizo login com senha vazia", () => {
  cy.postLogin({ senha: "" }).as("response");
});

When("realizo login com login vazio", () => {
  cy.postLogin({ login: "" }).as("response");
});

When("realizo login com login nulo", () => {
  cy.postLogin({ login: null }).as("response");
});

When("realizo login sem informar a API Key", () => {
  cy.postLogin({ omitirApiKey: true }).as("response");
});

When("realizo login com API Key inválida", () => {
  cy.postLogin({ apiKey: CHAVE_INVALIDA }).as("response");
});

And("o retorno deve conter os dados da sessão do usuário", () => {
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
          expect(response.body).to.have.property("ativo", true);
          expect(response.body.access_token).to.be.a("string").and.not.be.empty;
          expect(response.body.refresh_token).to.be.a("string").and.not.be
            .empty;
          expect(response.body).to.have.property("roles");
          expect(response.body.roles).to.be.an("object");
        },
      );
    }
  });
});

// ========================================

When("consulto endpoint de login de usuario", () => cy.chamarEndpointSwagger("login").as("response"));
Then("endpoint de login de usuario responde conforme esperado", () => cy.get("@response").then((r) => expect(r.status).to.eq(400)));
When("consulto endpoint de login de cliente", () => cy.chamarEndpointSwagger("loginCliente").as("response"));
Then("endpoint de login de cliente responde conforme esperado", () => cy.get("@response").then((r) => expect(r.status).to.eq(400)));