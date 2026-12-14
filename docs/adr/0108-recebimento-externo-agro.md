# 0108 — Recebimento integral de compra externa da Agro

A entrada de uma compra da Agro exige uma NF já confirmada, com vínculo Bling da empresa ativa, XML da compradora e itens de estoque. O operador precisa das permissões de compras e recebimento. Alterações da origem, divergências de unidade e mudanças de revisão impedem o lançamento. O fluxo interempresa permanece separado.

Uma transação bloqueia a nota, a compra e os produtos em ordem de ID. A data deve respeitar a emissão, o corte e a última movimentação do produto na Agro. O custo inclui as parcelas de frete rateadas nos itens. O livro mantém o valor da proprietária e o saldo local por CNPJ e depósito. A quantidade física compartilhada aumenta uma vez. A repetição na mesma data preserva o movimento. Outra data exige revisão.

A migração 0022 verifica o vínculo entre a entrada e todos os itens recebidos, inclusive no fim da transação. A validação bancária aceita a parcela antes ou depois da entrada física. Receber não liquida parcelas nem cria novas obrigações. A migração exige bloqueio de DDL e deve ser ensaiada em cópia representativa. Após registrar entradas da Agro, restaurar a cópia anterior em ambiente separado para avaliar eventual retorno. Não excluir movimentos históricos.
