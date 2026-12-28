# 0149 — Recebíveis e lançamentos bancários no laboratório CDC

O laboratório importa contas, títulos, operações e lançamentos por identificação da Mercadovet. A política de parcelas exclusiva do 3.0 inicia vazia no título importado. Referências a vendas, contas, títulos e operações devem pertencer à importação. O responsável histórico é mapeado sem criar acesso. Não há chamada a serviços de baixa ou consulta bancária.

O principal liquidado deve coincidir com a soma das baixas realizadas, excluídas as estornadas. A entrada líquida inclui juros e desconto. As verificações diferíveis do PostgreSQL são executadas ao fim de cada transação capturada, após o registro das contrapartidas e antes do checkpoint. A reentrega não cria um novo lançamento. A conta homônima da Agro permanece fora da sincronização.

O cenário usa um título de R$ 21, recebimento parcial de R$ 10, juros de R$ 1 e abatimento de R$ 0,25, estorno e transferência de R$ 20. Recusa lançamento de R$ 4,99 para baixa de R$ 5. Títulos de compras com referência a parcela continuam bloqueados até o mapeamento de compras. Ainda faltam revisões de títulos, despesas, agendamentos e conferência gerencial completa. Não habilitar em produção.
