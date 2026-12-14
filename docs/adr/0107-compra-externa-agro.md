# 0107 — Confirmação da compra externa da Agro

A Agro pode confirmar uma compra normal de estoque vinculada à NF-e de um fornecedor externo no Bling. As permissões de operação e confirmação de compras são obrigatórias no contexto da Agro. As revisões da nota e do rascunho, a identificação da compradora no XML, a contraparte e os itens são conferidos antes da gravação. A regularização entre empresas continua separada.

A transação preserva a NF, encerra a edição e grava um título patrimonial por parcela, com a conta prevista da compradora. A repetição não cria títulos. Qualquer falha desfaz a confirmação e todas as parcelas lançadas. O frete externo permanece no custo de aquisição. O recebimento físico continua bloqueado e a confirmação não altera o caixa.

O operador financeiro pode baixar e estornar as parcelas em conta da Agro. O PostgreSQL exige vínculo com a compra confirmada e preserva as condições anteriores para títulos de transferência interna. Uma mudança posterior da nota no Bling não desfaz compromissos já lançados.

As migrations finance 0015 e purchases 0021 alteram restrições e funções no PostgreSQL. Antes da implantação, medir bloqueios em cópia representativa. A reversão das restrições anteriores exige uma base sem compras externas confirmadas nem baixas dessas compras. Com operações novas, restaurar a cópia anterior em ambiente separado para avaliação.
