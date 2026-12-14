# 0106 — Compra de estoque pelo Bling na Agro

A Agro ativa pode criar um rascunho a partir de uma entrada normal de fornecedor externo. A alteração da ADR 0093 é restrita ao vínculo com o Bling. A compra manual continua bloqueada na Agro.

O operador de compras deve estar no contexto individual da Agro. A conexão precisa corresponder ao CNPJ ativo, com a compradora identificada pelo XML. O serviço confere revisão, fornecedor, itens, unidades, composição e parcelas informadas. A trava da nota serializa reenvios. O registro aprovado preserva o conteúdo de origem, mesmo quando uma nova consulta encontra diferenças.

A migração 0020 de compras permite a origem Bling apenas com ID externo na Agro. Mantém os bloqueios de transição, recebimento, movimento e título e a validação da empresa ao vincular a nota. A alteração da restrição verifica a tabela de compras e exige bloqueio de DDL. Medir em cópia antes da implantação. Havendo rascunhos Bling da Agro, o retorno à restrição anterior exige restaurar a cópia prévia. Não apagar documentos nem alterar sua origem.
