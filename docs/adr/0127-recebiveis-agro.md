# 0127 — Registro explícito de contas a receber da Agro

A confirmação manual ou pelo Bling segue a ADR 0022. Nenhum título nasce da confirmação, da importação ou da migração. Quem possui acesso a vendas, consulta financeira, operação financeira e recebimentos na Agro pode registrar um título da venda confirmada. A consulta financeira independente mostra somente títulos existentes. Estornos exigem operação e permissão específica de estorno.

O principal é o valor comercial dos produtos com desconto deduzido e frete cobrado adicionado. Ajustes gerenciais da receita, custos, taxas e impostos não mudam a dívida do cliente. O lançamento não duplica receita na DRE. A baixa usa principal, juros, abatimento e valor efetivo. O principal fica reservado em baixas futuras, com movimento bancário na data indicada.

O vínculo existente de um título por venda permite um vencimento e múltiplas baixas. Não dividir automaticamente pelos dados de comissão ou parcelas do Bling. O banco verifica o vínculo por empresa, valor e situação. A operação usa trava do domínio e revisão. A repetição do mesmo registro não duplica a cobrança. O cancelamento integral manual ou pelo Bling exige estornar antes todas as baixas e cancela o título na mesma transação do estoque.

A migração finance 0017 depende de sales 0033. Não reverter em base com recebíveis da Agro. Não alterar títulos históricos da Mercadovet. Parcelamento por vencimentos independentes, comissão e devolução parcial exigem entregas próprias.
