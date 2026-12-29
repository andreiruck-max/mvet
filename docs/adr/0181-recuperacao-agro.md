# 0181 — Recuperação de vendas canceladas da Agro

Estende a ADR 0028 no contexto individual da Agro. O administrador informa
motivo e taxa. O formulário vincula o envio à empresa, revisão e chave única.
A migração 0036 permite as duas empresas e vincula cada recuperação ao titular
da venda por chave estrangeira composta. A reversão da migração exige ausência
de recuperações da Agro. Preservar o livro e restaurar cópia isolada anterior
para ensaiar retorno.

A recuperação mantém a competência e os consumos históricos. Valida a cadeia
de estoque e lança a reversão do estorno na Agro. Impede título histórico,
devolução ativa, cobertura ativa e lançamentos interempresas pendentes de
estorno. Para o Bling exige o vínculo aprovado e origem compatível com a
conexão. Atualiza a revisão local da conferência sem consultar a API.

A taxa corrigida altera o lucro. Recalcular a comissão de lucro pela regra
já vinculada à venda e registrar a diferença na mesma transação. A base de
produtos permanece inalterada. Nenhum título ou pagamento é gerado.
