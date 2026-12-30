# ADR 0188 — Compra externa manual da MVet Agro

## Decisão

Usar o mesmo modelo Purchase, o formulário e os serviços de cálculo de
aquisição, confirmação, recebimento e cancelamento. A entrada manual exige
contexto individual da Agro e permissões da operação. O servidor determina a
titularidade. A identificação enviada pelo formulário serve apenas para
detectar trocas de contexto. As rotas de edição e ação manual excluem
importações. O cadastro compartilhado não autoriza utilizar uma conta ou
categoria da outra empresa.

O rascunho não gera títulos. Na confirmação, a soma das parcelas deve fechar
com a nota e cada parcela gera um título. Uma nota mista movimenta estoque
somente pelas mercadorias e distribui frete externo entre elas. O financeiro
do fornecedor exclui frete externo e impostos de entrada fora da nota.
O consumo aparece em Despesas sem segunda obrigação. A bonificação não
gera título. A confirmação com recebimento ocorre em uma transação.

O preço digitado admite dez casas. A multiplicação fiscal precede o
arredondamento monetário. O custo operacional usa seis casas. O valor
fiscal de maior precisão fica nos componentes da linha. O bloqueio dos
valores originais de XML continua valendo para o Bling.

Cancelar exige motivo e revisão atual. Primeiro estornar qualquer baixa.
Se houve recebimento, o serviço confere a última movimentação ativa da
proprietária e registra a operação inversa. O histórico permanece no livro.

## PostgreSQL

A migration purchases 0025 depende de finance 0023 e purchases 0024.
Adapta as restrições de estado e seis funções de origem. Interrompe se
encontrar uma definição diferente da esperada. A origem manual exige
identificador externo vazio e não pode assumir vínculo de importação.
Para o Bling permanecem obrigatórias as verificações fiscais anteriores.

Ensaiar travas e tempo de execução em cópia independente antes de qualquer
implantação. A reversão é bloqueada se houver compras manuais da Agro
fora de rascunho. Nesse caso, preservar os livros e avaliar recuperação
por cópia verificada em ambiente separado. Não apagar operações para
forçar reversão. Nenhuma autorização de produção faz parte desta decisão.

## Pendente

A geração de títulos específicos de ST e DIFAL externos continua separada.
A identificação fiscal de fornecedores sem documento não é inferida pelo
nome. A compra entre empresas identificadas deve seguir o fluxo próprio.

## Regressão do formulário

A primeira execução no navegador detectou data em branco ao abrir uma compra
com instância nova. Inicializar a data local explicitamente para os dois
CNPJs. ManualPurchaseTests.test_form_defaults_for_both_companies verifica
o campo em ambos e o passo decimal de dez casas na Agro. Os dez casos
locais da compra manual passaram após o ajuste.
