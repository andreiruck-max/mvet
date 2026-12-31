# 0198 — Inventário por titular e data-base

Decisão de 31/12/2026. Portar #294 conservando a migration 0012_inventory_snapshot como ramo paralelo, unir o grafo em 0020 e adicionar o escopo em 0021. PostgreSQL mantém a proteção contra UPDATE e DELETE. A origem histórica é Mercadovet. O escopo nulo identifica o Grupo. O documento guarda os filtros, referências do livro, datas de operação e registro, valores e impressão digital. A reemissão verifica o conteúdo antes de renderizar.

O relatório agrega o livro por titular, produto e local com o bloqueio transacional de estoque. A projeção do Grupo usa invoices e trace com corte temporal. Preserva a margem remanescente no depósito conforme a mesma rotina da DRE. Ajustes adicionais são zero enquanto não houver outro ajuste reconhecido pelo serviço. A existência de saldo positivo consolidado não comprova a regularização de um titular.

## Ensaio e transição

Usar exclusivamente a cópia descartável test_mvet_history do fluxo Historical migration. Executar scripts/parity/rehearse.py source e target da mesma revisão do 3.0 com o mesmo diretório de evidências e CHECK_CDC_SCHEMA=1 para a origem auditada. O ensaio compara linhas, movimentos, alertas, inativos e versões em seis datas. Não reexecutar serviços comerciais sobre uma restauração real. Validar a sequência de identificadores após a restauração.

Na captura sintética, incluir inventory_inventorysnapshot com os demais eventos de estoque. Conferir a referência pelo identificador original, digest e versão. Reservar identificador local em colisão. Repetir a transação não cria nova posição. Alterações, remoções ou divergência do conteúdo são conflitos. Comparar os dados no mesmo checkpoint antes de liberar consultas. O destino nunca transmite uma posição de volta. Não ativar publicação, slot ou agendamentos na origem operacional. Homologação real e ativação dependem de autorização.
