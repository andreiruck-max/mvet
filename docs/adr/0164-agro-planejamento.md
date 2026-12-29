# 0164 — Planejamento de compras da MVet Agro

Em Compras, a empresa selecionada determina a rota de planejamento. O Grupo não gera cotação. A consulta exige leitura de estoque e operação ou relatório de compras. A exportação exige ainda a permissão de exportar compras. A troca de empresa invalida o acesso pela rota anterior.

Os depósitos e SKUs são compartilhados. Saldo, saídas por venda, estornos, compras a receber e última entrada comercial são consultados por titular. Na Agro o mínimo sem política própria é zero. O saldo negativo entra na necessidade de reposição. A sugestão usa o mesmo arredondamento da Mercadovet. Os fornecedores disponíveis no filtro da Agro vêm das compras normais recebidas pela Agro. Os filtros persistem separadamente na sessão.

O PDF e a planilha de cotação usam a identidade da empresa ativa e o CNPJ cadastrado. A exportação registra auditoria e não gera pedido, título nem movimentação. Os testes usam a importação sintética do Bling para confirmar que o recebimento troca quantidade pendente por saldo sem abater duas vezes.

A liberação desta consulta preserva as restrições dos serviços de escrita de estoque. A conciliação de inventário da Agro continua bloqueada até a validação dos ajustes por titular e dos custos históricos.
