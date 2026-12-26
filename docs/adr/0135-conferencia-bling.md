# 0135 — Conferência horária de saldos Bling

O indicador depende de cobertura contínua, e não do último acesso ao extrato. O worker usa os registros diários publicados e a fila existente, revalida o responsável e serializa solicitações por vínculo. A prioridade de carteiras afeta somente a ordem de processamento. A identidade permanece o ID externo da conta na conexão.

A publicação exige as fases de registros e exclusões completas. Somente o espelho, a cobertura, a fila e a auditoria da consulta são atualizados. A igualdade é uma comparação de saldos líquidos. Para investigar uma divergência, consulte o valor anterior ao período e as diferenças diárias.
