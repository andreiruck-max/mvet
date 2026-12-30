# ADR 0186 — Demonstrativos da Agro por competência

## Decisão

Usar os indicadores, as previsões, os rótulos de fechamento e os formatos PDF e
Excel comuns às empresas. O saldo da Agro vem do livro mensal do parceiro e,
quando fechado, do snapshot preservado. A exportação não cria baixas ou títulos.

O pagamento da Agro é registrado por parceiro. Exibir o principal por dia e
parcela contratual, sem atribuir arbitrariamente um pagamento líquido a cada NF.
O modo compacto agrupa por venda. Exibir os valores econômicos uma vez por
venda e restringir custos e impostos a quem pode ver custos e margens.

## Conferência

A comissão dos recebimentos é recalculada nas condições vigentes no corte.
A diferença entre a variação do livro por venda e essa comissão é um ajuste.
Assim, uma revisão no mesmo mês pode mudar a composição em relação a um
livro que lança o ajuste separadamente. A variação contratual mostrada no
quadro tributário inclui a parcela futura e não deve ser somada ao líquido.
A compensação de dívida anterior também é informativa.

Considerar as datas de registro e efetivação de baixas e estornos. Para
reconstituir custos e tributos, usar a primeira revisão posterior de cada
campo alterado. Revisões simultâneas de outros campos não substituem o valor
anterior. A consulta não modifica os dados da venda.

## Verificação

Testar ambos os níveis de detalhe, permissões, revisão posterior ao corte,
estorno, compensação e previsão. Conferir pagamento, completo e auditoria
com o mesmo parceiro e período. O histórico de revisões fica na auditoria
ou sob pedido explícito. A comparação visual usa a referência da Mercadovet
e preserva o verde da Agro. O ensaio sintético não homologa dados reais.
