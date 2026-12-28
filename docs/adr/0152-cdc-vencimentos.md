# 0152 — Reagendamento e preservação de programações no laboratório

O serviço schedule_title pode mudar vencimento, conta prevista e notas sem criar uma FinancialTitleRevision. A conferência compara o título com a origem no mesmo ponto e mantém o limite de data do documento. A parcela contratual conserva o vencimento histórico. A mudança de valor continua exigindo revisão compatível.

O laboratório direciona finance_duepayment para lab_duepayment, com sequência própria e vínculo aos identificadores da Mercadovet. A cópia guarda inclusive o estado habilitado da origem. O executor do Financeiro consulta apenas finance_duepayment, que não recebe essas programações. O laboratório não aciona o executor. Uma baixa efetivada na origem chega pelos eventos de operação e lançamento já existentes. Uma operação vinculada à programação precisa ser uma baixa do mesmo título.

PurchaseStream preserva o dia 20 na parcela, verifica a edição para o dia 22 e o reagendamento para o dia 25. Confere a programação ativa isolada, ausência de lançamento antecipado, desativação vinculada à baixa e reentrega sem duplicidade.

A tabela é exclusiva do laboratório. Qualquer ativação futura requer conferência de saldo, titular, conta, datas, permissões e desativação prévia da execução no sistema antigo durante a virada autorizada. Não há promoção automática para a fila operacional.
