# 0174 — Conferência durante o escoamento da fila

29/12/2026. Laboratório PostgreSQL da transição Mercadovet.

Após observar transações, medir a fila antes de carregar o histórico para comparação.
Enquanto houver eventos posteriores ao ponto aplicado, devolver a quantidade e
o atraso sem carregar os registros para uma comparação prematura. Permanecem
as validações por transação, a validação da publicação e a confirmação do slot
somente após a gravação no destino.

Repetir a medição depois das leituras, inclusive em ciclos ociosos. Se a origem
confirmar uma transação durante a leitura, adiar a comparação até o consumo dela.
O ensaio injeta uma inclusão nesse intervalo e verifica que, na tentativa seguinte,
a fila pendente impede uma nova leitura integral das alíquotas.

A medição consulta o WAL disponível e tem custo proporcional ao volume pendente.
O lote final pode exigir duas medições e a comparação ainda carrega o histórico
em memória. Validar esses custos antes do uso com o volume operacional.
