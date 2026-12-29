# 0165 — Inventário, estoque e preços da Agro

## Operação

Em MVet Agro, use Estoque → Saldos e preços. O saldo e o custo médio pertencem ao depósito selecionado e à titular. O preço usa o custo da Agro no depósito padrão ativo ou, na ausência dele, no primeiro ativo fora do Full. Confira o depósito de referência na tela. Preço fixo prevalece sobre markup individual e geral. A alteração do mínimo do SKU afeta o planejamento da Agro. O cadastro do SKU e os depósitos são compartilhados.

A consulta exige leitura de estoque. A exibição de custos exige acesso a custos. Contar um SKU exige também operação e ajuste de estoque. Acréscimos exigem acesso ao custo e referência válida. Para uma posição sem custo, use a conciliação com custo informado. O administrador configura preços, importa inventários e confere o Bling. O Grupo não executa esses fluxos.

## Conciliação

Baixe o modelo Excel em Conciliar inventário. Use somente a parcela pertencente ao CNPJ selecionado, mesmo em depósitos compartilhados. A planilha não identifica a titularidade física por conta própria. O formato JSON legado continua disponível. Uma posição histórica inclui os movimentos posteriores. A posição atual substitui os saldos informados. A opção de zerar ausentes deve ser usada apenas em contagens completas do depósito e da empresa. Confira a prévia antes da confirmação.

Cada ajuste cria movimento auditado. Vendas, CMV histórico e títulos não são reprocessados. O mesmo arquivo pode ser aplicado separadamente em cada CNPJ. Na mesma empresa o reenvio não duplica o ajuste. A troca de empresa entre abas e mudanças no estoque invalidam a confirmação anterior.

## Conferência com Bling

Selecione os dois depósitos e confira o SKU. Consultar não altera o saldo. A correção exige seleção de campo, destino, motivo, revisão e confirmação. A consulta salva, a credencial, a aprovação, o histórico e o controle de tentativas incertas são separados por empresa. Se a resposta de uma escrita externa for perdida, confira o resultado no Bling antes de encerrar a tentativa. O laboratório usa respostas simuladas e mantém a rede bloqueada.

## Migração e recuperação

As migrations 0019 de inventory e integrations preservam os registros e atribuem à Mercadovet as consultas e correções legadas. O histórico de inventário mantém os identificadores. A unicidade do arquivo passa a considerar a titular. A projeção física do produto permanece compartilhada e a posição contábil é consultada por empresa. Execute check_inventory na cópia isolada após a migração. Para retorno após gravações da Agro, restaure um backup verificado em base independente. Não reverta as restrições de unicidade sobre dados das duas empresas.

A homologação com credenciais operacionais e dados reais continua pendente de autorização.
