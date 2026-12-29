# 0177 — Dashboard por titular

A tela, a API, a evolução e a exportação por canal usam a empresa resolvida
pelo middleware. Sem contexto multiempresa, o comportamento legado usa a
Mercadovet. A rota compartilhada de exportação permite à Agro somente o tipo
dashboard. A autorização de leitura permanece independente da exportação.
O canal é validado no conjunto do titular, inclusive em chamadas diretas.

A migration core.0020 mantém preferências prévias na Mercadovet e exige uma
linha por usuário e empresa. A gravação compara a empresa exibida com a sessão
atual. Uma aba antiga recebe 409. A ordenação não movimenta o Financeiro.
O arquivo de preferências da captura mantém o vínculo histórico exclusivo da
Mercadovet. Para reverter o esquema após uso simultâneo, preservar as ordens
separadas antes de restaurar uma restrição de unicidade apenas por usuário.

O indicador de compras mede pedidos externos confirmados ou recebidos. A consulta
geral de compras da Agro permanece pendente. Não apontar o cartão para a lista
da Mercadovet. A visão Grupo exige consolidação gerencial própria.
