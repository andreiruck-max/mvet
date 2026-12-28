# 0157 — Retomada integrada da publicação sintética

O cenário IntegratedStream reúne os contratos disponíveis de tributos, canais, catálogo, estoque, vendas, compras, consumo, financeiro, comissões e auditoria. A cópia inicial e sua posição de leitura são gravadas na mesma transação do destino. Uma atualização na origem durante a cópia precisa chegar no primeiro ciclo.

Uma segunda transação reúne 600 eventos de auditoria, entrada de duas unidades por R$ 12, pagamento parcial de R$ 5 e estorno que deixa débito de R$ 1 no livro de comissões. O lote excede o limite indicativo de 500 mensagens. O teste exige sua aplicação integral antes do evento posterior, fecha as conexões entre ciclos e retoma pela posição persistida.

O teste verifica saldo, custo médio, lançamento bancário único, comissão, despesas operacionais da DRE por empresa, preservação da conta da Agro e ausência de programação ativa no destino. Ao final, a posição confirmada no slot deve coincidir com a gravada no 3.0.

A reconexão não substitui o ensaio de reinício do contêiner. A carga sintética não certifica capacidade para o volume de produção nem cobre tabelas ainda sem contrato.
