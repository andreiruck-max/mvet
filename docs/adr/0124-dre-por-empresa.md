# 0124 — DRE por empresa e soma gerencial

Reutilizar a DRE por competência com empresa explícita no servidor. Manter a Mercadovet como padrão dos relatórios existentes. Autorizar a Agro com core.view_dre da empresa ativa. Exigir os dois CNPJs autorizados na visão Grupo, com acesso à DRE em ambos. Aplicar o controle também às URLs diretas. Ler as colunas na mesma transação de leitura.

Na Agro, a transferência valida toda a diferença de custo contra a cobertura de vendas (ADR 0122). Excluir as variâncias da entrada vinculada e de seu estorno. Manter revisão e contrarrevisão na venda original. Preservar outras variâncias e separar o principal das parcelas de juros, despesas e custos.

A soma gerencial inclui apenas resultados registrados. Se uma venda confirmada no período tiver a chave de uma NF Mercadovet para Agro importada ou de um vínculo fiscal inverso vigente, exibir os resultados individuais e suspender a soma. Número, série ou valor semelhantes são insuficientes para eliminar uma venda. A soma não representa consolidação contábil. Margens internas não realizadas, impostos da fornecedora sem registro próprio e vendas manuais sem chave requerem conciliação específica.
