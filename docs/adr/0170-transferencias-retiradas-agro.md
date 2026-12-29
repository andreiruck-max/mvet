# 0170 — Transferências bancárias e retiradas da Agro

A tela de fluxo de caixa dá acesso às transferências internas e às retiradas. Uma transferência movimenta duas contas distintas da Agro com sinais opostos em uma transação. Não cria títulos, não altera o resultado da DRE e não transmite instruções ao banco. O serviço mantém a identificação histórica dos envios da Mercadovet.

A previsão integra apenas o fluxo projetado. A confirmação conserva os dois lançamentos e altera a situação e a data efetiva da operação. A conta com transferência prevista deve permanecer ativa até confirmar ou cancelar a previsão. O extrato da Agro mostra somente lançamentos realizados. Um pedido de cancelamento desatualizado não pode produzir um estorno.

A migração finance.0023 estende a verificação de origem do estorno aos registros de transferência realizados. Permanecem as verificações de titularidade, equilíbrio dos dois lançamentos e imutabilidade do histórico. A reversão da migração exige verificar a existência de transferências da Agro, incompatíveis com a restrição anterior. Não excluir lançamentos para reverter a estrutura.

O relatório usa as baixas classificadas como retirada e os respectivos estornos, por data efetiva, empresa, conta, mês e favorecido. O lançamento de sócio não se torna despesa operacional. O Grupo continua sem permissão de escrita.
