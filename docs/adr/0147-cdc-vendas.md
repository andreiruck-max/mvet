# 0147 — Vendas, itens e consumos no laboratório CDC

O contrato cobre sales_sale, sales_saleitem e sales_saleconsumption. A origem descartável usa a lista explícita de campos legados e tipos compatíveis do Django. A aplicação exige vínculos já importados de canal, depósito, regra, produto, comissionado e operações quando presentes. Os usuários de criação, confirmação e cancelamento usam o mapa de operadores aprovado. Uma coincidência de identificador local é insuficiente.

No snapshot a venda é inserida temporariamente como rascunho dentro da transação do destino. Após inserir itens e consumos, restaura-se o estado histórico antes do commit. Nenhum gatilho é desligado. A captura posterior segue a ordem do WAL. Os campos JSON são comparados em texto canônico do PostgreSQL para evitar diferenças de driver ou perda de precisão.

A conferência cruza a saída e a operação de retorno com a venda. O teste recusa um cancelamento que referencia uma abertura de estoque. Não há chamadas aos serviços de confirmação, pagamento ou geração de títulos. O laboratório não certifica a importação de títulos, devoluções parciais, revisões fiscais e de custo ou a DRE. As proteções de revisão permanecem ativas. A migração operacional exige cobertura dessas dependências e testes de volume.

## Detalhamento de taxas extras

Após #242 o contrato inclui sales_saleextracost. A soma monetária das linhas da mesma venda e empresa deve coincidir exatamente com extra_costs_total na cópia inicial e ao final de cada transação capturada. A conferência ocorre após o lote de edições para que a substituição das linhas de um rascunho seja atômica. O teste rejeita uma venda com diferença de um centavo. Uma nova entrega dos mesmos eventos mantém o custo deduzido uma única vez na contribuição.
