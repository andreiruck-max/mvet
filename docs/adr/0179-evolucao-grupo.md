# 0179 — Evolução comercial e detalhes dos indicadores

O painel do Grupo compara o período selecionado com o mesmo intervalo do ano
anterior ou uma segunda janela explícita de até 366 dias. Em ano não bissexto,
29 de fevereiro corresponde ao último dia do mês. Não calcular variação
percentual quando a base for nula ou negativa. A margem varia em pontos percentuais.
Não comparar estoque ou caixa atuais como se fossem saldos históricos.

A projeção da DRE controla as eliminações e suspende a análise comercial em
caso de conflito. As vendas confirmadas compõem a série mensal e o comparativo
por empresa e identificador de canal. Canais homônimos continuam separados.
O filtro sales_channel não rateia despesas nem altera o resultado da DRE.
O parâmetro channel continua inválido no Grupo. A API respeita as mesmas regras.
A ordem das linhas é uma preferência local do usuário neste navegador. O Grupo
não grava no ERP. O navegador conserva apenas nomes de indicadores.

O detalhamento da Agro usa a mesma consulta do cartão de compras e do cartão
de parcelas, com permissões distintas. Não libera o cadastro geral de compras
nem inclui títulos manuais no saldo de compras a pagar.
