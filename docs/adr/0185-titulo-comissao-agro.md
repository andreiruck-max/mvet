# 0185 — Título consolidado de comissão da MVet Agro

A referência funcional é o vínculo explícito de apps/commissions/obligations.py
da main auditada. O cadastro, a liberação e o pagamento da Agro são próprios.
A migração commissions 0014 acrescenta AgroTitleLink e uma referência opcional
e única de AgroPayment à operação financeira. Não converte pagamentos antigos.
Os gatilhos verificam origem, empresa e correspondência de baixa e estorno.

## Autorização e seleção

O administrador na Agro confere o beneficiário e o histórico. Pode vincular
um título manual de comissões já apropriadas, aberto com saldo, em contas a
pagar da Agro, a um parceiro sobre lucro. O parceiro de canal anterior ao
cadastro individual pode ter plano sobre lucro sem perfil. A aplicação
valida versão, ausência de outro vínculo em aberto e de baixa futura ativa.
Exige cobertura das liquidações anteriores pelos registros do parceiro.
A conferência humana identifica as baixas antigas, pois os dados anteriores
ao vínculo não oferecem correspondência inequívoca por operação.

## Aplicação

O valor é o principal liquidado mais o saldo positivo da comissão. Se o
total ficar em zero, cancelar o título sem liquidações. Se houver valores
pagos, preservá-los. Uma queda adicional fica no saldo do parceiro e pode
compensar liberações futuras. Um título quitado não é reaberto para gerar
uma nova dívida. Se um estorno reabrir outro título, distribuir o saldo em
ordem de vencimento. O último absorve o excedente.

Recebimento, estorno, revisão de plano, correção comercial e de CMV,
devolução e revisão tributária ajustam títulos pendentes sob o bloqueio
do domínio. No recálculo tributário, consolidar por parceiro após processar
as vendas para evitar um encerramento transitório. A passagem do tempo
libera recebimentos futuros na posição. A ação administrativa de atualizar
o saldo reconcilia o título em aberto quando só a data mudou.

A baixa exige permissões de Financeiro e gestão de comissões. O pagamento
líquido usa a operação de baixa já criada e uma chave derivada dela. Não
gerar outro débito ou custo. A data bancária é a data efetiva. O fechamento
da Agro mantém o reconhecimento pelo registro no livro. Uma baixa retroativa
também precisa de saldo na data informada. O estorno financeiro produz o
registro negativo correspondente. Não deduzir por semelhança uma associação
entre pagamentos antigos e operações anteriores ao vínculo.

A atualização acontece na mesma transação da origem. Em caso de falha,
reverter o conjunto. Preservar backup compatível antes de qualquer reversão
de schema, pois remover os vínculos impediria distinguir pagamentos manuais
de baixas pelo Financeiro.
