# 0123 — Simulação de fornecimento a margem zero

A consulta combina custos de duas empresas e fica restrita ao master no contexto da Agro. Simular somente o menor valor entre a falta rastreável e o saldo positivo do fornecedor no mesmo depósito. Não descontar XML pendente sem depósito confirmado.

Usar o custo de saída da Mercadovet e a alíquota vigente escolhida para essa empresa. O imposto incide sobre o preço. Dividir o custo por (1 − alíquota em fração), arredondar o total por linha a centavos, calcular o imposto a centavos e mostrar o resíduo. O unitário a seis casas é informativo. Não incluir frete, descontos ou outras despesas. A simulação perde validade com mudanças de saldo, custo ou tributação e não altera a base fiscal.
