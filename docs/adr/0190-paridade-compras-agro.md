# 0190 — Compras e fornecedores da Agro

Data de decisão 30/12/2026. Complementa as ADRs 0187 a 0189.

O diretório de fornecedores continua compartilhado. Alterar os dados comuns
exige autorização nos dois titulares. As observações históricas permanecem
na Mercadovet. A Agro guarda texto próprio com revisão por fornecedor e
audita a alteração por identificador e versão. A edição exige permissões
locais de operação de compras e gestão de fornecedores.

O planejamento e a ficha consultam a mesma última compra comercial recebida
por SKU e titular em todos os depósitos. A classificação usa data da compra,
identificador da compra e do item para desempate. Cancelamentos, bonificações
e consumo ficam de fora. O vínculo é derivado e muda com o histórico.

A entrada manual e a conferência Bling usam o rateio fiscal existente.
O total informado por NCM substitui o tributo correspondente nos itens
do grupo. A base é o valor líquido de cada linha. A distribuição preserva
os centavos do total. A obrigação externa permanece separada do fornecedor.

Após finance 0024, purchases 0026 permite cancelar rascunhos manuais
com motivo e sem movimentações. A 0027 cria SupplierNote exclusiva da Agro.
As reversões recusam descartar observações ou invalidar cancelamentos
já registrados. Em caso de falha, manter o histórico e ensaiar a correção
numa restauração isolada. Nenhuma carga histórica integra esta mudança.

Aplicar todas as migrations até purchases 0028 na mesma execução de migrate.
A 0028 impede o post_migrate de gerar permissões CRUD globais para a nota.
Uma base descartável que tenha parado na 0027 deve repetir o ensaio a partir
da cópia anterior. A 0028 não exclui registros históricos de permissões.
