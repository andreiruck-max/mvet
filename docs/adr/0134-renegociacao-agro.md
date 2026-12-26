# 0134 — Renegociação de vencimentos da Agro

O master no contexto individual da Agro pode antecipar ou prorrogar o saldo de uma venda confirmada com título aberto. Exigem-se as permissões de consulta financeira, operação financeira e recebimento. O título conserva datas e valores contratuais. A numeração, o valor de cada parcela e as operações de baixa e estorno ficam preservados. O acordo não registra juros, desconto, comissão, receita, estoque ou movimento bancário.

A prévia assinada vale 30 minutos e vincula operador, título, versão, motivo, saldos e datas. A confirmação bloqueia o domínio e o título, recalcula o acordo e rejeita divergências. A revisão do título avança junto com o registro imutável e a auditoria. O PostgreSQL confere a sequência anterior de datas, a origem, a revisão, a quantidade e a ordem dos vencimentos. A migração finance 0021 impede reversão com histórico existente.

A agenda e o caixa projetado usam a última versão. Uma parcela sem saldo preserva a data vigente, inclusive quando uma devolução ou uma baixa futura consumiu todo o saldo. Se o estorno liberar principal, ele volta à última data pactuada. Parcelas parcialmente liquidadas admitem mudança do prazo restante. O realizado segue o livro bancário.

Nos relatórios, a variação compara a data atual à original, mesmo após vários acordos. Uma parcela que voltou à data inicial sai do filtro de alterações. O histórico no recebível conserva todas as versões.
