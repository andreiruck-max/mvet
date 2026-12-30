# ADR 0187 — Cadastro compartilhado e histórico individual de fornecedores

O cadastro Supplier já é único por documento não vazio. Não duplicar o
fornecedor por CNPJ comprador. Nome, documento, contatos e situação são
compartilhados. A Agro não exibe nem recebe o texto livre das observações
legadas. O salvamento conserva esse campo e registra os demais no histórico.

Na Agro, operar compras ou consultar relatórios de compras permite pesquisar
o cadastro. Para cadastrar são necessárias as permissões de operar compras
e gerenciar fornecedores. Para alterar ou inativar um cadastro compartilhado
pela Agro, exigir ambas as permissões nos dois CNPJs. O Grupo não opera.
As rotas antigas continuam sujeitas ao contexto da Mercadovet.

O histórico comercial, os preços e o resumo JSON exigem consulta de relatórios
da Agro. A seleção da empresa vem do contexto validado. A consulta filtra
compras, itens, parcelas e títulos pela empresa. Somar compras confirmadas
e recebidas sem juntar parcelas. Listar também rascunhos e cancelamentos no
histórico, fora do total. Exibir preços só de compras recebidas. Um pagamento
parcial reduz o saldo da parcela, sem reduzir o total comprado.

As parcelas do fornecedor não incluem obrigações tributárias de terceiros.
O histórico cobre o modelo Purchase. Transferências internas com documento
próprio continuam nas telas interempresas. Esta entrega não libera o fluxo
de compra manual nem modifica as restrições do estoque.
