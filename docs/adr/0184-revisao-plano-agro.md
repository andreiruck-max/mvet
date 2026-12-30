# 0184 — Revisão de planos e conferência de comissões da Agro

## Decisão

A confirmação fixa o parceiro, a base e a condição original. Uma regra de
canal pode atender muitas vendas. Cada alteração posterior grava uma
AgroPlanRevision exclusiva do plano. A sequência guarda ator, motivo, versão
da venda, percentual, eventual valor fixo, cronograma, principal efetivo,
custo e liberação antes e depois. A ausência de cronograma explícito continua
significando parcela única na data da venda. Reprogramar sem observação usa
o motivo padrão da ADR 0053. Ajustar a condição exige motivo.

O serviço exige gestão de comissões na Agro, bloqueio do domínio, plano e
venda, versão de ambos e chave do pedido. Repetir a operação idêntica
devolve o registro anterior. Mudar o conteúdo da chave ou enviar uma revisão
vencida bloqueia a operação. A migração aditiva commissions 0013 protege o
histórico contra edição e exclusão, verifica a sequência, a titularidade,
a base e o custo na venda confirmada. Não há conversão de planos antigos.

Para percentual, reutilizar a base de produtos ou o lucro antes da comissão
e os arredondamentos da ADR 0059. Fixar zero é diferente de retirar o valor
fixo. Alterações de valor usam a mesma SaleCorrection das revisões
automáticas. Não gerar um segundo custo na DRE. Correções comerciais, de CMV,
imposto, devolução e estorno consultam a regra vigente. Uma alteração de
datas ou de condição com custo igual não gera correção fictícia de venda.

## Recebimentos e fechamento

A Agro distribui o principal do livro financeiro na ordem dos vencimentos.
A revisão preserva quantidade, ordem, valor agregado e distribuição do
principal já efetivado ou reservado, incluindo baixas futuras. Alterar o
prazo do comissionado não muda o título da venda. Pagamentos ao parceiro
permanecem no livro. Se a nova liberação for menor que o valor pago, o
saldo negativo é absorvido por liberações posteriores do mesmo titular.

A posição mensal usa apenas a última versão existente até o corte e os
valores da venda reconstruídos pelas correções. O mês da mudança recebe a
diferença. A previsão usa o cronograma do corte. Devoluções reduzem o fim
do cronograma e o estorno restaura o valor da venda. A memória de auditoria
identifica revisões sem levar o histórico detalhado aos modelos de parceiro.

A conferência histórica exige administrador com gestão na Agro. Confere o
custo na venda e a liberação a partir da distribuição por parcela para
planos confirmados sobre lucro, incluindo fixos. O registro de auditoria
identifica revisões tributárias e divergências. Não há correção em lote,
edição de recebíveis ou transferência entre empresas.

## Recuperação

Testar restauração do banco de desenvolvimento antes de reverter. Após a
primeira revisão, reverter apenas o código ou apagar a tabela retiraria a
condição vigente da apuração. Preservar o histórico e corrigir por nova
revisão ou restaurar em conjunto a versão compatível e seu backup.
