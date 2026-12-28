# 0148 — Correções de vendas no laboratório de transição

O contrato inclui sales_taxratechange, sales_saletaxrevision, sales_salecostrevision e sales_salecorrection. No snapshot, as revisões históricas são importadas como registros imutáveis. Na captura, uma revisão pendente só pode acompanhar uma atualização da mesma venda confirmada dentro da transação de origem. Os gatilhos existentes validam os estados anterior e posterior. A chave de revisão é aplicada somente à atualização correspondente. Uma revisão incompatível ou sem alteração correspondente impede avanço do lote.

O operador depende da associação de identidade já auditada. Nenhum serviço comercial é reexecutado. A conferência lê os campos JSON como texto canônico nos dois bancos. O cenário cobre ajuste fiscal, custo e frete, reentrega e rejeição de CMV incompatível. Não certifica mudanças de depósito, reabertura, cálculos de comissão derivados ou DRE. As devoluções próprias da Agro não são eventos da Mercadovet.
