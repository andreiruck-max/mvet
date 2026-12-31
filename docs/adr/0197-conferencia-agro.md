# ADR 0197 — Conferência da Agro pelo titular do plano

## Decisão

As rotas de conferência, detalhe e pagamentos da Mercadovet utilizam
CommissionPlan, Entry e Payment. Na Agro a fonte são os planos AgroPlan,
as revisões, o principal efetivado no Financeiro e o livro AgroPayment.
Reutilizar a projeção de posições da Agro e os filtros de período da
Mercadovet. Conservar o critério de pagamento por parceiro da ADR 0186.

O estado do recebimento compara o principal efetivado ao valor da venda.
A liberação usa o contrato vigente. O estado de pagamento pertence ao
parceiro. Exibir separadamente saldos a pagar e a compensar. Não atribuir
pagamentos a notas por semelhança de valor ou data. A consulta não cria
título, pagamento, alteração de estoque ou revisão.

## Permissões

Exigir contexto exclusivo da Agro. A gestão de comissões permite consultar
todos os parceiros da Agro. O nome do cliente e a busca por cliente exigem
também consulta de vendas. Na consulta pessoal exigir permissão específica
e perfil ativo do próprio usuário. Um parâmetro de parceiro não amplia essa
seleção. Um identificador de plano fora dela retorna 404. A consulta pessoal
omite principal, dados bancários, responsável e texto interno das revisões.
O Grupo mantém a consolidação gerencial existente.

## Validação

Testar vencimentos revisados, devolução, reversão, recebimento futuro,
cancelamento, saldo devedor, histórico de pagamentos, filtros, troca de
identificador, inativação e revogação. A consulta pelo navegador retorna
do detalhe com o filtro de recebimento preservado. Sem migration.
