# 0191 — Catálogo compartilhado e movimentos de estoque da Agro

Decisão de 30/12/2026. Complementa as ADRs 0019, 0029 e 0122 a 0125.

## Autoridade sobre dados

Os formulários usam o titular da sessão. O POST inclui a empresa da tela e
a troca de empresa entre abas exige recarregar. O Grupo continua em consulta.
Não se habilitam comandos legados de importação no segundo CNPJ.

Criar SKU novo exige operar estoque e gerir produtos na empresa ativa.
Editar a estrutura existente, alterar composição, gerenciar depósitos,
marcas e categorias ou inativar e excluir exigem a respectiva permissão
e operação de estoque nas empresas ativas. A edição do mínimo na ficha
usa somente a autorização local. A Agro nunca herda o preço ou mínimo
legado da Mercadovet. O preço fixo e o markup continuam restritos ao master.

## Livro físico e titularidade

Entradas, saídas, ajustes, fracionamentos, kits e transferências usam a
operação imutável, a trava de estoque e os saldos por empresa e depósito
já existentes. A saída avulsa exige saldo próprio. A venda com saldo
negativo continua no fluxo comercial. O estorno manual não pode desfazer
uma perna de fornecimento, compra, venda ou conciliação. O detalhe usa
as posições anterior e posterior do titular. O agregado do produto serve
para conferência física e não fixa o custo da outra empresa.

Kits não têm valor próprio somável. Na listagem da Agro, a disponibilidade
por depósito considera o componente limitante antes da paginação.
Novas saídas manuais vinculam o kit à operação na auditoria. O estorno
usa os consumos efetivos mesmo se a composição mudar. Saídas antigas sem
identificação do kit permanecem no livro dos componentes, sem reconstrução.

## Conferência

A transferência física carrega o custo entre depósitos do mesmo CNPJ.
A NF de fornecimento muda a propriedade no mesmo depósito. O ensaio
de transferência após NF confere a diferença interna por depósito, a
soma física, o resultado do Grupo e o estorno na ordem correta. Continua
válida a simulação pelo custo dividido por um menos a alíquota. O documento
fiscal real e o tributo comprovado mantêm seus valores na apuração.

Sem mudança de esquema. Para recuar o código, preservar o livro, as políticas,
os vínculos e a auditoria. Não remover registros da Agro nem repetir entradas.
