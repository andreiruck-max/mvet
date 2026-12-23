# 0128 — Comissão automática da MVet Agro

## Regra e autorização

A Agro usa um cadastro próprio de comissionados e uma sequência imutável de regras por canal. O gestor com permissão de comissões no contexto individual da Agro informa nome, base e percentual. Cada confirmação manual ou pelo Bling fixa a última regra ativa do canal. Desativar ou alterar o percentual preserva as vendas anteriores. Não copiar nomes, percentuais, pagamentos ou regras da Mercadovet. Não recalcular automaticamente o período anterior à implantação.

O banco valida a empresa do canal, o vínculo com a venda, o valor da comissão original e os estornos. Uma comissão positiva exige plano. O livro da Mercadovet permanece separado. Os relatórios de vendas da Agro mostram a comissão apenas com acesso a custos. A consulta de comissões exige permissão de gestão e não exibe CMV ou margem.

## Formação e realização

Usar as bases da ADR 0059. Para produtos, deduzir o desconto e excluir frete. Para lucro, considerar a contribuição antes da comissão, com piso zero. Reconhecer o custo integral uma vez na venda. Alterações de CMV ou imposto recalculam o lucro com o percentual original e registram uma correção da venda quando muda o valor devido.

A posição atual usa o principal liquidado até hoje, excluindo baixas estornadas. O título permanece opcional conforme ADR 0127. Sem recebimento vinculado não há liberação. Não duplicar no módulo de comissões o lançamento do financeiro. O principal inclui o frete cobrado e exclui ajustes gerenciais. Juros não aumentam a comissão. Quando existirem parcelas comerciais, o principal recebido quita primeiro o vencimento mais antigo. A comissão de lucro é dividida igualmente pelas parcelas, com arredondamento acumulado. Para produtos a liberação é proporcional ao principal total.

O gestor registra pagamentos já efetuados e estornos vinculados com justificativa. O saldo disponível é a soma liberada menos pagamentos líquidos. Recalcular sob trava antes de aceitar o registro. Saldo negativo compensa a próxima liberação do mesmo comissionado, inclusive após correção de venda, cancelamento ou estorno de recebimento. Não criar despesa, título ou movimento bancário adicional.

## Implantação

Os quatro modelos da Agro usam a autorização existente core.manage_commissions por empresa. Não gerar permissões CRUD individuais no post_migrate. A migração de opções preserva autorizações já existentes.

Aplicar commissions 0009, commissions 0010 e sales 0034 juntas com as demais migrações do 3.0. Não reverter em base com regras, planos, correções ou pagamentos da Agro. A consulta apresenta posição acumulada atual. Fechamento mensal histórico e vínculo a títulos de pagamento da Agro ficam para outra entrega.
