# 0102 — Parcelas da NF de fornecimento entre empresas

Na origem da venda, o master pode lançar as parcelas quando as quantidades de todas as linhas de estoque da NF estiverem integralmente regularizadas. Uma NF mista exige tratamento próprio. A obrigação é pelo valor e vencimento das parcelas conferidas da compra. O vínculo único com cada parcela torna o reenvio idempotente inclusive quando mais de uma venda compartilha a NF.

A operação registra o contas a pagar na compradora. A fornecedora não recebe um título espelho. O caixa muda na baixa financeira. Estornar a transferência física preserva a dívida documental. Para invalidar a NF inteira, estorne as regularizações e cancele a compra. O cancelamento requer estorno de pagamentos existentes. A edição do rascunho fica bloqueada enquanto houver títulos vinculados.

Nesta etapa o banco admite títulos apenas da empresa principal. O teste simula a fornecedora ativa em transação isolada. A liberação do segundo CNPJ para operação e financeiro continua pendente.
