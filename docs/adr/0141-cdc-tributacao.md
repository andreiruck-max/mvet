# 0141 — Captura de regras tributárias em laboratório

A origem descartável reproduz as colunas de sales_taxrule da main auditada. O destino é o schema Django migrado do 3.0. Criar o slot antes das gravações no destino evita espera por transações antigas no mesmo cluster. O snapshot exportado precede uma alteração retroativa e uma inclusão concorrente.

O consumidor passa pelo controle de pedidos do painel. Vincula as regras à Mercadovet, compara a linha anterior, exige titularidade e origem registradas e bloqueia alterações e exclusões locais das linhas importadas. Um identificador já ocupado interrompe o lote, inclusive quando pertence à Agro. A sequência pode avançar mesmo em rollback. Lacunas nos identificadores são aceitáveis. A trava e a variável de sessão são defesas de laboratório, não substituem privilégios separados no servidor.

O primeiro cenário mantém o slot para forçar reentrega. O segundo confirma a última transação observada somente depois do commit externo no Django. Em rollback não confirma nada. Se a confirmação se perder, a releitura avança a posição sem repetir o efeito. Executar em banco novo, pois TransactionTestCase limpa os cadastros após o ensaio. Não há serviço contínuo. Atraso, pendências e conferência global ficam desconhecidos. Não aplicar em produção. Ainda faltam os demais contratos, controle de privilégios e conferência integral dos indicadores.

## Conferência do lote fiscal

O laboratório compara todas as colunas das regras importadas em ordem de identificador. A conferência é adiada se há transação posterior ao ponto aplicado. A verificação não inclui regras próprias do destino. Uma divergência desfaz o lote, registra incidente e preserva o ponto confirmado. Após correção independente, o reprocessamento deve aplicar os registros pendentes uma única vez. A validação parcial nunca libera a integridade global ou o corte. O custo da leitura integral restringe este ensaio ao cadastro fiscal sintético.
