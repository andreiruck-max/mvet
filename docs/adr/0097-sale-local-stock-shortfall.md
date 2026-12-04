# ADR 0097 — Quantidade sem saldo próprio na saída de venda

Uma venda pode exceder o saldo do seu CNPJ em um depósito, inclusive quando há
estoque do mesmo SKU em outro local ou de outra empresa. Para cada saída física
da venda, o excedente é a quantidade que saiu menos o saldo positivo disponível,
limitado a zero no mínimo. Um déficit anterior pertence aos movimentos anteriores.
Cada componente de kit segue a mesma regra.

A quantidade anterior do proprietário no local é obtida sob o lock de estoque e
gravada no movimento imutável. Movimentos anteriores à migration conservam seus
dados originais. Para esses registros, a consulta usa a soma assinada do livro até
o movimento anterior do mesmo proprietário, SKU e depósito. A venda exibe a saída
apontada pela sua operação de estoque, inclusive o histórico após um estorno.

O dado mede o descoberto na saída. Identificar a fornecedora e baixar uma
pendência exigem documentação e alocação específicas. Uma compra posterior de
terceiro preserva o vínculo e o CMV original. Esta consulta não lança um novo
movimento, título ou ajuste de resultado.
