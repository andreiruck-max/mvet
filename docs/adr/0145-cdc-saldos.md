# 0145 — Saldos de estoque por titular e depósito no laboratório

A origem sintética publica depósitos e saldos com o catálogo. O snapshot importa depósitos e produtos antes dos saldos. Os saldos capturados recebem empresa 1 na aplicação. A chave original é preservada e a referência precisa pertencer à importação. Uma colisão interrompe o lote.

A tabela auxiliar lab_primary conserva os totais originais da Mercadovet para comparar o próximo evento. Em cada transação, a soma dos saldos importados precisa corresponder à quantidade e ao valor históricos do SKU. O custo informativo usa as posições positivas ou, na ausência delas, as negativas, com arredondamento em seis casas. Sem quantidade, permanece a referência histórica. A projeção compartilhada inclui também os saldos locais e da Agro, sem gravar nessas posições.

O teste combina dois depósitos da Mercadovet e o mesmo SKU da Agro. Quatro unidades a R$ 12 mais duas a R$ 20 resultam em seis unidades, R$ 88 e custo informativo de R$ 14,666667. A exclusão de uma posição da Mercadovet preserva a da Agro. Divergência de soma e exclusão de produto protegido são ensaiadas separadamente.

Limites: somente PostgreSQL descartável. As travas, a leitura integral e a proteção do produto compartilhado ainda exigem validação com gravações simultâneas da Agro. O ensaio não importa operações nem o livro de movimentos, não realiza baixa e não homologa CMV. Não habilitar em produção.
