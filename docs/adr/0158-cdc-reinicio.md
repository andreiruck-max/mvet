# 0158 — Reinício e retenção de WAL na publicação integrada

O laboratório CDC no GitHub Actions reinicia o contêiner synthetic-cdc entre a confirmação do primeiro lote e a leitura de uma transação com 3.000 registros de auditoria, recebimento de compra, baixa e estorno de comissão. Origem e destino são bancos descartáveis distintos no mesmo PostgreSQL 16. O teste compara o identificador do cluster antes da operação e após a recuperação, exige nova hora de inicialização e confere o checkpoint e a posição confirmada do slot. Fora desse fluxo, o teste padrão apenas reconecta.

A distância medida em bytes vai de restart_lsn até a posição de escrita corrente do cluster. Inclui trabalho do destino e de outros bancos no mesmo cluster. Não mede o espaço em disco efetivamente liberado. O teste verifica a disponibilidade do WAL, a continuidade das confirmações e o avanço de restart_lsn após duas novas transações e checkpoints no laboratório.

No ensaio local com reinício por pg_ctl, a distância após a drenagem era de 4.234.256 bytes. O primeiro checkpoint isolado não bastou para reduzi-la. Após os dois eventos seguintes e checkpoints, ficou em 47.824 bytes. Esses números dependem da carga e não definem limites de produção. Fila vazia não dispensa a supervisão da retenção. Não executar checkpoints forçados como rotina operacional.

Ficam pendentes dimensionamento sustentado, falha abrupta e ensaio em servidores independentes. Nenhuma configuração de produção foi modificada.
