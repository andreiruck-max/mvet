# 0133 — Parcelas e cobrança da Agro

Esta decisão amplia a ADR 0127. Um título continua vinculado a cada venda registrada no financeiro. No cadastro de um título novo, o operador pode informar até 60 vencimentos distintos e crescentes a partir da venda. Preenche as parcelas posteriores e confere a diferença que cabe à primeira. A soma deve fechar o principal em centavos. O plano financeiro é independente das informações comerciais de comissão e do Bling.

O título guarda o plano original. A migração finance 0020 mantém os registros anteriores com plano vazio e um único vencimento. O PostgreSQL valida a origem, as datas, a soma e a imutabilidade do plano. O serviço exige revisão, trava a obrigação, valida a parcela e inclui seu número na identidade do recebimento. O histórico registra o número na operação original. Um estorno vinculado a essa operação libera o principal correspondente. Não reverter a migração após cadastrar planos parcelados.

A devolução consome primeiro os últimos saldos em aberto, preservando baixas existentes. O excesso recebido permanece como crédito do cliente no título. O estorno recompõe o saldo. Se o retorno ocorreu antes da criação do título, a recomposição do principal aumenta a última parcela. Um pagamento futuro reserva principal e entra no caixa somente na data informada. Cada saldo aberto entra uma vez na projeção. Não há nova receita, comissão ou lançamento bancário por cadastrar o plano.

A agenda mostra cada vencimento pendente. Os filtros de cliente, NF, datas e situação são aplicados antes da paginação e da exportação. A consulta exige acesso financeiro na Agro. A exportação exige também permissão de exportação financeira e registra a operação na auditoria.
