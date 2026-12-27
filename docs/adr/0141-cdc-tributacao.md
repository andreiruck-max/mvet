# 0141 — Captura de regras tributárias em laboratório

A origem descartável reproduz as colunas de sales_taxrule da main auditada. O destino é o schema Django migrado do 3.0. Criar o slot antes das gravações no destino evita espera por transações antigas no mesmo cluster. O snapshot exportado precede uma alteração retroativa e uma inclusão concorrente.

O consumidor passa pelo controle de pedidos do painel. Vincula as regras à Mercadovet, compara a linha anterior, exige titularidade e origem registradas e bloqueia alterações e exclusões locais das linhas importadas. Um identificador já ocupado interrompe o lote, inclusive quando pertence à Agro. A sequência pode avançar mesmo em rollback. Lacunas nos identificadores são aceitáveis. A trava e a variável de sessão são defesas de laboratório, não substituem privilégios separados no servidor.

O teste não avança o slot para forçar reentrega. Não há serviço contínuo. Atraso, pendências e conferência global ficam desconhecidos. Não aplicar em produção. Ainda faltam os demais contratos, controle de privilégios, confirmação da origem após commit durável e conferência integral dos indicadores.
