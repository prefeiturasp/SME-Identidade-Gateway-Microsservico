# language: pt

Funcionalidade: API - Validação de e-mail existente

  Cenário: Validar se o e-mail informado existe para o CPF
    Quando consulto o endpoint de validação de e-mail existente
    Então a resposta deve confirmar que o e-mail existe
