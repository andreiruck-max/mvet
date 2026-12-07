# 0065 — Competência por item sem estoque

As consultas de despesas e da DRE projetam diretamente os itens de compras confirmadas ou recebidas. O valor reconhecido é o custo de consumo já apurado pelo módulo Compras. A classificação gerencial posterior e a competência são independentes do documento fiscal. Uma correção explícita mantém o item original protegido pelos controles de histórico e registra o motivo e os valores anteriores e novos em AuditLog. A atualização não materializa lançamentos de despesa, parcelas, pagamentos ou estoque.

As parcelas são compartilhadas por todos os itens da nota. A informação por item é um rateio gerencial do principal. Liquidações atuam sobre o título financeiro identificado na conferência e conservam as proteções contra repetição e revisão concorrente.
