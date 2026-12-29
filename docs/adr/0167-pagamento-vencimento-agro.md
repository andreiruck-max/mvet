# 0167 — Pagar no vencimento na Agro

O 2.0 em 1f5bdaa registra imediatamente uma liquidação datada do vencimento. A opção da Agro segue o mesmo comportamento nos títulos já atendidos pela tela de pagamento (despesa, compra Bling e NF interempresa). Não inicia pagamento bancário ou agendamento recorrente. As programações legadas da Mercadovet continuam separadas.

A confirmação exige contexto individual da Agro, permissões financeiras e de pagamento, conta ativa do CNPJ, versão atual do título e vencimento não ultrapassado. A baixa usa o saldo remanescente sob bloqueio. O serviço regular de liquidação valida a origem e registra a operação e o lançamento. Nova confirmação com versão anterior não pode debitar novamente. Para juros, desconto, atraso ou baixa parcial continua disponível o formulário manual.

O teste com despesa de 100, baixa parcial de 40 e confirmação de 60 verifica a data, a conta e a ausência de duplicidade. A regressão inclui acesso indevido, ação ambígua, conta de outro titular e revisão obsoleta.
