# 0155 — Pendências por transação confirmada no laboratório

No fluxo sintético pgoutput v1, a verificação do lote mede os eventos de inclusão, alteração e exclusão de transações confirmadas acima do checkpoint. A posição comparada é a do COMMIT, inclusive após perda da confirmação de leitura. A contagem exclui cabeçalhos e mensagens de relação. O atraso em segundos usa o relógio da origem e o instante de confirmação mais antigo ainda pendente. A consulta não avança o slot.

O painel exibe a última medição. Na falha os dois campos voltam a desconhecido para evitar apresentar uma fila vazia por engano. Fila zerada não certifica a integridade global. As travas de encerramento continuam exigindo a conferência completa e a autorização de virada.

DurableTaxFeed limita a leitura a um lote pequeno e confirma três eventos restantes em duas transações, com atraso positivo. Após a drenagem, a medição passa para zero. O cenário também verifica recuperação, reentrega e ausência de valores obsoletos em caso de falha.

A leitura integral das mudanças pendentes tem custo proporcional ao volume no slot. Medir a carga e o atraso em cópia autorizada antes de decidir a estratégia de monitoramento contínuo. Não há acesso ao banco real.
