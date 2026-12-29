# 0182 — Revisão comercial de vendas da Agro

A correção de venda confirmada usa os campos de apps/sales/corrections.py
da referência 1f5bdaa. Produtos, descontos e frete recebido compõem a receita
com o ajuste gerencial histórico. O campo Outros custos permite corrigir
custos adicionais preservando as taxas discriminadas originais. Não editar
diretamente os itens, a nota aprovada ou a competência. O CMV usa prévia
assinada e revisão própria. O Grupo não opera vendas.

Somente o master no contexto individual pode corrigir. Impedir alteração de
receita com recebível histórico ou parcelas incompatíveis. Bloquear correções
com devolução ativa, classificação interna ou fornecimento regularizado ativo.
Uma troca de canal preserva o plano original. O cálculo acompanha sua base de
produtos ou lucro. Na ausência de plano, o custo de comissão informado pelo
master não cria dívida nem pagamento. A migração sales 0037 exige a correção
auditada correspondente para essa exceção. Antes de voltar à regra anterior,
verificar custos sem plano em cópia isolada. Não apagar registros históricos.

A troca de depósito devolve e baixa os componentes hoje pelo custo histórico.
O movimento vigente deve corresponder aos consumos imutáveis, inclusive após
recuperação. Devoluções e estornos conservam a alíquota específica da venda.
Para imposto em valor, o operador declara a redução e o estorno repõe a mesma
quantia. Reembolsos exigem crédito e devem ser estornados antes da devolução.
