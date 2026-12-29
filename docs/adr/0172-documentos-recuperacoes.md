# 0172 — Documentos de origem e recuperação de vendas

O leitor do laboratório mantém sete arquivos da origem separados das filas operacionais. Eles preservam as notas importadas de compras e vendas, os códigos alternativos de produtos, as ocorrências de compra, os históricos de importação, as correções de estoque e as opções de conferência. O arquivo exige a conexão de origem 1 onde aplicável, as relações previamente importadas e o mapeamento dos usuários. Não copia a conexão, não executa serviços de negócio e não dispara tarefas externas.

A referência do 2.0 não registra o resultado da conferência da compradora no XML. A cópia histórica usa UNKNOWN. O documento recebido, o documento aprovado e as alterações de revisão continuam separados. Esses arquivos ainda não substituem os vínculos operacionais para exibição ou reimportação.

A recuperação de venda é aplicada diretamente à Mercadovet. A revisão precisa acompanhar a mudança de cancelada para confirmada na mesma transação. A proteção existente do banco verifica a chave, o autor, as taxas e os movimentos. O ensaio cruza a saída original, a devolução e a nova saída por produto e depósito. O custo dos itens continua associado ao consumo original. O saldo considera todos os movimentos, sem registrar novos lançamentos.

DocumentStream e RecoveryStream validam atualizações, reentrega, exclusão de ocorrência e rejeição de vínculo ausente sem avanço do ponto de retomada. RecoverySnapshot valida uma recuperação anterior à cópia. RecoveryConflict simula uma taxa divergente e exige reversão integral. Os cenários usam bancos PostgreSQL descartáveis, com publicação e slot criados apenas no laboratório.
