# 0166 — Cobertura da captura de alterações no laboratório

Em 28/12/2026, os modelos gerenciados dos módulos apps.* da main 1f5bdaacc3941f3f66323458bb2a3999cedca4dd somam 79 tabelas. O ensaio histórico coleta apenas os nomes de tabelas e colunas em PostgreSQL antes das migrações. A comparação com os contratos do leitor e scripts/parity/pending_tables.json deve ser exata para a referência atual. Referências anteriores continuam como regressão de migração.

O leitor usa o nome para ordenar os campos recebidos no pgoutput. Coluna ausente, inesperada ou repetida interrompe a leitura. Ao atualizar a main, revisar o código e o esquema, ajustar os contratos ou justificar pendências, atualizar a matriz documental e incluir a referência no fluxo histórico. A comparação não verifica tipos, regras de negócio, tabelas internas do Django ou objetos não gerenciados.

Há 50 contratos com destino direto e quatro de arquivo (programação financeira, configuração de entrada, recorrência e lotes de CRM). Os 25 restantes incluem integrações, notificações, controle de acesso, empresa, preferências e recuperação de venda. Não transferir segredos nem ativar rotinas externas por cópia de configuração.

Aberturas e conciliações do inventário entram como histórico imutável da Mercadovet, sem repetir o processamento do estoque. Uma tentativa de exclusão na origem interrompe a transação do destino sem avançar o ponto de retomada e exige análise. O ensaio InventoryHistoryStream confere autoria, reentrega, bloqueio local, isolamento do mesmo resumo na Agro e ausência de movimentações. Este escopo não libera migração real.
