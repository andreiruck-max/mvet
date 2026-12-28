# 0151 — Consumo e obrigações fiscais no laboratório de transição

Após o ADR 0150, o ensaio inclui o plano de contas, itens sem estoque, alterações de competência e vínculos de ST e DIFAL externos. As categorias devem pertencer à importação da Mercadovet. Na cópia inicial os vínculos de hierarquia são aplicados depois dos cadastros, inclusive quando o pai tem ID maior. A validação rejeita ciclos ou profundidade superior a oito níveis. Colisões com contas preexistentes interrompem a carga. Ainda é preciso conferir a correspondência dos cadastros estruturais na restauração completa.

Itens de consumo não geram movimento. Em uma compra exclusivamente de consumo o recebimento fica sem operação de estoque. A correção gerencial preserva a competência original do item. O vínculo fiscal aponta para título próprio, com validação do valor por tipo de tributo e respeito à revisão auditada do título. Não há execução de pagamentos.

O cenário ConsumptionStream confere no seletor de Despesas três parcelas de obrigações distintas, R$ 10 do fornecedor, R$ 2 de ST e R$ 1 de DIFAL. A DRE sintética da Mercadovet reconhece R$ 13 uma única vez. Após a alteração de competência de janeiro para fevereiro, o valor sai de janeiro e aparece em fevereiro. A Agro permanece zerada. Uma tentativa de classificação com ID da Agro bloqueia o lote e mantém a posição anterior.

O teste não certifica a DRE completa nem a equivalência de todos os relatórios com a origem. O histórico de auditoria geral e os pagamentos agendados dependem de contratos próprios.

O mesmo cenário acrescenta uma despesa direta de R$ 9, corrige para R$ 8 com revisão conjunta da despesa e do título e cancela a obrigação. As despesas operacionais passam por R$ 22, R$ 21 e R$ 13. O gatilho do ADR 0046 permanece ativo. A permissão temporária de edição aplica-se somente ao título e à despesa vinculados à revisão da transação. A reclassificação simples continua sujeita ao gatilho normal.
