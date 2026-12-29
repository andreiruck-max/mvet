# 0171 — Histórico de notificações e conferência bancária

O laboratório de replicação lógica preserva nove tabelas adicionais da Mercadovet em tabelas de arquivo isoladas. Os identificadores nesse arquivo pertencem ao sistema de origem. As cinco tabelas de alertas não substituem a central de notificações, as preferências, as configurações ou as evidências de backup do destino. As quatro tabelas bancárias registram contas externas, vínculos, movimentos consultados e dias conferidos. Não criam lançamentos, conexões ou tarefas no Bling.

A conta externa admite apenas a conexão de origem 1. O vínculo financeiro exige uma conta já importada do mesmo titular. O usuário de origem precisa de correspondência em lab_actor. Leituras exigem um alerta no arquivo e não podem antecipar sua revisão. A rotina compara as imagens anteriores, rejeita alterações locais em registros sincronizados e confere o arquivo ao concluir o lote. Uma falha impede o avanço do ponto de retomada.

Os ensaios NotificationStream e BankHistoryStream cobrem carga, alterações, reentrega, exclusões, leitura órfã, tentativa de vínculo com a Agro e preservação dos dados locais. A cópia de uma condição automática não habilita o agendador. O histórico arquivado ainda não alimenta as telas operacionais. A promoção ou consulta do arquivo exige validação própria antes do corte.

Cobertura esperada sobre a main 1f5bdaacc3941f3f66323458bb2a3999cedca4dd após a conferência do esquema em PostgreSQL

- 50 contratos com destino direto no laboratório.
- 13 contratos de arquivo, incluindo os nove deste incremento.
- 16 tabelas pendentes de contrato ou de decisão explícita sobre exclusão. A lista continua em scripts/parity/pending_tables.json.

O laboratório continua isolado. Não usar os ensaios como autorização para criar publicação, slot ou cópia no banco operacional.
