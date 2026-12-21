# language: pt

Funcionalidade: Tela de login do painel administrativo

  Contexto:
    Dado que estou na tela de login do painel administrativo
  
  Cenário: Acessar o painel com credenciais válidas
    Quando preencho as credenciais cadastradas
    E envio o formulário de login
    Então devo sair da tela de login

  Cenário: Exibir os campos de acesso
    Então os campos de usuário e senha devem estar visíveis
    E o botão Entrar deve estar desabilitado

  Cenário: Mostrar e ocultar a senha
    Quando preencho a senha cadastrada
    E alterno a exibição da senha
    Então a senha deve ficar visível
    Quando alterno a exibição da senha
    Então a senha deve ficar oculta

  Cenário: Habilitar o botão Entrar ao preencher as credenciais
    Quando preencho as credenciais cadastradas
    Então o botão Entrar deve estar habilitado

  Cenário: Não acessar o painel com credenciais inválidas
    Quando preencho as credenciais sem acesso
    E envio o formulário de login
    Então não devo sair da tela de login

    
