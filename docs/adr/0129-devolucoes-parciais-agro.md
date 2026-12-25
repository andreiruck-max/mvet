# 0129 — Devolução parcial de vendas da MVet Agro

## Registro

Na empresa Agro, o operador precisa de acesso a vendas, operação e cancelamento. Usar a venda confirmada manual ou do Bling. Cada operação trata uma linha. Informar quantidade, valor líquido dos produtos devolvidos após o desconto correspondente e justificativa. O sistema não possui preço de venda individual para todas as linhas. Cabe ao operador conferir o valor com o documento. A confirmação exige prévia assinada válida por 30 minutos. Mudança de venda, título, data ou dados exige nova conferência. Reenvio idêntico não duplica a operação.

Preservar quantidade em pelo menos uma linha e valor de produtos superior ao desconto. Cada retorno reduz o valor registrado em produtos. O desconto original, o frete, as taxas, o DIFAL e os demais ajustes permanecem. Nas vendas com regra, recalcular o imposto da venda remanescente. Para imposto manual, exigir a redução explícita, inclusive zero. Preservar a base original de auditoria e a comissão já paga. A comissão devida usa a regra fixada na confirmação e o novo resultado ou valor de produtos. Abater a redução das últimas parcelas comerciais primeiro.

## Competência e estoque

O resultado gerencial muda na competência da venda. A entrada ocorre hoje no depósito original. Usar os componentes consumidos na venda e distribuir o custo corrigido da linha conforme os valores originais de saída. Apurar o custo proporcional acumulado com seis casas para evitar perda de centavos em devoluções sucessivas. Restituir a parcela de margem interna ao estoque consolidado e retirar a mesma parcela do realizado na data da venda. Reduzir a quantidade descoberta antes de regularizar faltas.

A operação é atômica. Manter o livro de saídas e os itens originais, criar revisões de custo e venda e guardar vínculos dos movimentos na devolução imutável. Bloquear vendas classificadas como internas, regularizações ativas e baixas futuras sem estorno. Após o primeiro retorno, bloquear cancelamento integral e correção manual de custo. A devolução do saldo final e o estorno de devoluções precisam de fluxos próprios.

## Recebimentos

Sem título, não criar cobrança. Um título registrado depois da devolução já nasce pelo saldo comercial. Preservar o valor original do título existente e descontar apenas devoluções posteriores ao registro. O principal baixado acima do saldo comercial aparece em Créditos de clientes. Conferir descontos e retenções antes de definir o dinheiro a devolver. Um estorno de baixa recalcula essa posição. Não emitir nota, alterar o Bling, liquidar o crédito nem registrar saída bancária automaticamente.

## Implantação

Aplicar inventory 0018 e sales 0035 com PostgreSQL. Não reverter após uso. Nenhuma conversão de histórico ou nova permissão de cadastro.
