# ADR 0098 — Linha da venda nas reversões do estoque

Uma linha de kit e uma linha avulsa podem expedir o mesmo SKU na mesma
quantidade e pelo mesmo custo. O consumo gravado na confirmação identifica o
item comercial de cada saída. Cancelamento, recuperação e troca de depósito
criam novos movimentos. Cada novo movimento desses fluxos referencia o consumo
que lhe deu origem, dentro da mesma transação da venda.

O vínculo é imutável. O PostgreSQL verifica a cadeia até a saída original e a
correspondência de proprietário, produto, quantidade assinada e custo unitário.
Cada operação pode reproduzir um consumo apenas uma vez. A venda mantém seus
snapshots originais e o histórico de operações.

Na leitura de registros anteriores à migration, um vínculo direto continua
valendo. Em movimentos derivados antigos, o sistema verifica a cadeia e busca
uma correspondência única por produto, quantidade e custo unitário da perna.
Quando há mais de uma linha compatível, a interface pede conferência e mantém
visível a quantidade descoberta. A leitura histórica não grava atribuições.
