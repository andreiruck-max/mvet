# 0125 — Resultado gerencial interempresas

## Evidência e competência

Usar a transferência ativa do XML da Mercadovet ou as regularizações ativas da compra da Mercadovet fornecida pela Agro. No segundo sentido, conferir todas as quantidades da nota e a revisão da compra. Reconhecer a receita pelo documento uma vez, o custo pela saída da fornecedora e o tributo próprio pela apuração confirmada do emitente. A competência é a emissão. O master registra o valor em reais e o comprovante ou justificativa na empresa fornecedora. Exigir confirmação inclusive para zero. Não deduzir o tributo do preço nem repetir impostos de entrada. Pendências ficam fora da soma e suspendem o consolidado. Estorno exclui os efeitos da transferência da competência original, preservando evidências. Conferir separadamente eventual imposto que permaneça devido apesar do estorno.

Uma venda manual sem chave requer decisão explícita e evidência. A revisão perde efeito com a alteração da venda. A duplicidade vinculada ou detectada pela chave impede a consolidação. Corrigir a saída duplicada pelo fluxo de cancelamento da origem, sem excluir documentos nem fazer uma segunda movimentação na conferência. Nenhuma decisão cria títulos ou altera o saldo físico. A última decisão substitui a anterior com controle de versão, auditoria e proteção de alteração no PostgreSQL.

## Eliminações

A DRE geral de cada empresa inclui os fornecimentos confirmados. O filtro comercial por canal permanece restrito às vendas daquele canal. Na visão Grupo eliminar a receita e o CMV da fornecedora e descontar do CMV da venda externa a diferença entre custo documentado e custo de origem, na data da venda. Manter o tributo na competência fiscal da fornecedora. Assim uma nota posterior à venda corrige o custo original sem deslocar o imposto. A diferença pode ser negativa.

Distribuir o custo de origem proporcionalmente às quantidades cobertas em ordem de baixa com arredondamento acumulado a seis casas. O excedente conserva a diferença interna na posição do SKU, proprietário e depósito. Misturas seguem a média ponderada e o esgotamento libera o resíduo. Na devolução restaurar a fração original. Rastrear a diferença em transferências entre depósitos e fracionamentos. No fornecimento inverso ratear o total da NF pelas parcelas documentadas, mantendo custos externos no grupo.

Suspender a valorização e a consolidação em situações sem destinação comprovada da diferença, como reavaliações, baixas avulsas e devoluções sobre saldo negativo com diferença pendente. A posição física e os livros individuais permanecem disponíveis. Não utilizar valor consolidado como custo de baixa individual.
