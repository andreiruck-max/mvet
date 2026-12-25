# 0126 — Vendas manuais da MVet Agro

Ampliar a ADR 0121 para aceitar origem manual com ou sem nota. A restrição da venda continua limitando a Agro a duas origens e a comissão zero. As taxas extras acompanham o emitente pela chave composta existente. A migração 0033 não altera vendas anteriores. A reversão exige ausência de vendas manuais e taxas extras da Agro.

A sessão seleciona o CNPJ. A confirmação da empresa no formulário detecta abas antigas. As permissões individuais distinguem consulta, operação, confirmação, cancelamento, custos e margens. As rotas manuais filtram empresa e origem, inclusive na correção do CMV. A conferência de documentos importados continua exigindo permissões do Bling.

Aplicar a baixa e a devolução integral pelo livro da Agro. Bloquear cancelamento ou correção manual de custo enquanto houver cobertura interempresas ativa. A correção exige master, justificativa e prévia assinada. Preservar o CMV original. Manter a ADR 0022 para títulos e impedir comissões até que o módulo tenha isolamento por empresa.
