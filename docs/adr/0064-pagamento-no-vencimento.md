# ADR 0064 — Pagamento registrado com data de vencimento

O operador pode registrar no MVet um pagamento já agendado no banco. Para novas confirmações, a baixa ocorre na mesma transação da confirmação e usa o vencimento como data efetiva. Esta decisão substitui a espera pelo worker prevista na ADR 0058 para novas autorizações.

O serviço de liquidação valida a revisão, as permissões, a conta e o principal disponível. A baixa aparece uma vez no realizado na data registrada. O estorno de uma baixa futura segue a data original e reabre o principal. Autorizações antigas continuam revisáveis até a execução no vencimento, ou até a confirmação explícita pela nova tela.

A projeção diária da empresa inclui o saldo aberto por vencimento. Sem conta prevista, o valor aparece em linha própria. O operador que filtra por banco vê somente os valores atribuídos àquela conta.
