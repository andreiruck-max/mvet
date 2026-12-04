# ADR 0101 — Identificação da fornecedora na entrada de estoque

Uma NF de compra de itens de estoque fornecidos por outro CNPJ do grupo exige
mudança de proprietário no depósito. Confirmá-la como compra de terceiro
registraria somente a entrada na compradora. Uma nota mista segue a mesma
regra, pois as parcelas pertencem ao documento inteiro. Compras exclusivamente
de uso ou serviço continuam com o tratamento financeiro de seus itens.

O sistema compara o CNPJ da outra empresa com o cadastro do fornecedor, com
o documento preservado no rascunho e com as evidências da importação vinculada
à compradora. Na NF de saída da fornecedora, a chave identifica a emitente.
Na NF de entrada própria da compradora, o XML identifica a contraparte em
`dest`. Um novo download sem XML conserva a identificação já obtida.
Nome comercial e semelhança de valores não estabelecem esse vínculo.

A conferência mantém o rascunho editável. O serviço e o PostgreSQL impedem a
confirmação comum e o recebimento em trânsito. Se o vínculo empresarial só
for conhecido depois da confirmação, preservam-se os títulos já lançados.
Compras recebidas e estornos seguem sua trilha histórica. A migração
preenche o novo campo somente nos rascunhos existentes com documento
conhecido no cadastro.
