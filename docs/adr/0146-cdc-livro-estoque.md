# 0146 — Livro de estoque no laboratório de transição

O snapshot lê operações e movimentos da Mercadovet em ordem de identificador. A captura aceita novas linhas e preserva as referências de estorno. Alterações diretas em linhas imutáveis interrompem o lote. O operador histórico exige associação explícita e auditada com usuário existente, inclusive inativo, sem concessão de permissões.

O ensaio conserva os campos originais e preenche os saldos históricos do titular a partir dos valores do 2.0. A quantidade anterior por depósito parte do histórico completo em ordem de ID. Um acumulador transacional evita reler o livro a cada inserção. Operações comerciais não são reexecutadas.

A cada transação, a soma dos movimentos por produto e depósito deve coincidir com os saldos importados. Para REVERSAL, a operação original e o estorno precisam se anular em quantidade, valor e variação de custo, com a mesma contagem por produto e depósito. A conferência da saída de venda compara o negativo da soma de valor e variação de custo ao CMV histórico da operação.

O laboratório usa uma projeção sintética da venda para conferir o CMV. Não replica a venda integral nem certifica DRE, devoluções parciais ou o fechamento fiscal. Antes de produção ainda é preciso validar o histórico completo, a ordenação, o volume, as identidades e a conferência das vendas no mesmo ponto de captura. Não existe ativação operacional.

## Conferência por item

O ensaio também lê uma projeção de itens e consumos. Cada saída original de venda importada precisa estar vinculada exatamente uma vez a um item da mesma operação. Para um kit, o custo dos componentes é somado antes do cálculo unitário. O valor da saída inclui a variação de custo com o sinal do livro. O teste rejeita um rateio inconsistente com total preservado e a troca de uma saída pelo respectivo estorno. A leitura de referência não importa cadastros de vendas nem substitui a validação no mesmo snapshot da DRE.
