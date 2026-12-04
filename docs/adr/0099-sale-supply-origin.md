# ADR 0099 — Identificação parcial da fornecedora no consumo da venda

O saldo descoberto indica quantas unidades precisam de identificação de origem.
O vínculo com a fornecedora exige uma declaração explícita, com referência,
quantidade, usuário, movimento e consumo comercial. Um recebimento externo
posterior preserva a origem. A quantidade declarada fica pendente de
regularização pelo fornecimento documentado.

Cada alocação ou estorno é um lançamento imutável. A chave de reenvio identifica
a mesma solicitação. O limite é o descoberto histórico da saída, inclusive nas
vendas anteriores ao snapshot de quantidade. O PostgreSQL serializa as escritas
pela venda e protege CNPJ, linha, movimento, referência e saldo a identificar.
O cancelamento da venda ou substituição do depósito preserva as alocações da
saída antiga no histórico. A recuperação cria uma nova saída.

Registrar origem não movimenta estoque, banco, CMV ou títulos. No laboratório, a
fornecedora inativa pode ser identificada pelo master. Funcionários só podem
selecionar empresas ativas em que tenham consulta de estoque. O contexto Grupo
permanece somente leitura.
