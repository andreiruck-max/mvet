# 0130 — Devolução final, estornos, reembolsos e fechamento da Agro

Esta decisão complementa as ADRs 0127 a 0129. O contexto individual da Agro controla as ações e o extrato. A Mercadovet mantém os fluxos anteriores.

## Produtos e estoque

Em Devolução parcial ou total, o último item precisa consumir o valor líquido restante dos produtos. Manter a venda confirmada para preservar o histórico, o frete, o desconto original, as taxas, o DIFAL e demais ajustes. A receita não pode ficar negativa. A devolução integral de produtos difere do cancelamento da venda. O imposto manual continua a exigir a redução expressa. Não emitir nota nem atualizar o Bling.

Estornar da devolução ativa mais recente para a mais antiga, com motivo e revisão da venda. O estorno reverte quantidades e valores de cada componente, inclusive diferenças de custo, e registra novas revisões de CMV e de venda. O resultado segue a competência original. A regra de imposto vigente na competência e o percentual de comissão da confirmação são reaplicados. Preservar as devoluções e indicar os respectivos estornos no histórico.

Antes do estorno, conferir movimento posterior ativo do produto, fornecimento regularizado, classificação interna e reembolso em aberto. Esses vínculos bloqueiam o estorno enquanto vigentes. Se o título foi registrado após o retorno, recompor seu valor por revisão auditada. Se já existia, desconsiderar a devolução estornada no cálculo do saldo. Depois do último estorno, liberar novamente o cancelamento e a correção de CMV, respeitando os demais controles.

## Reembolsos e comissões no extrato

Registrar apenas saídas realizadas hoje na conta selecionada. O MVet não executa PIX, TED ou qualquer ordem externa. Exigir consulta e operação financeira e permissão de pagamento. Para desfazer uma saída, exigir consulta, operação e estorno financeiro. Pagamentos de comissões também exigem gestão de comissões. O lançamento e o respectivo vínculo são atômicos, com chave de reenvio. A contrapartida do estorno entra na mesma conta. Nenhum desses eventos gera nova despesa na DRE.

Em Contas a receber, consultar Créditos de clientes. Registrar reembolsos parciais ou integrais com conta, valor e referência. O limite é o menor entre excesso de principal baixado e principal efetivamente recebido após abatimentos, menos reembolsos ativos. Juros ficam fora do limite. Conferir retenções com os documentos. Bloquear baixas futuras ativas e o estorno dos recebimentos enquanto houver reembolso ativo. Um estorno de reembolso recompõe o crédito.

Na ficha do parceiro, deixar a conta em branco para registrar um pagamento já controlado fora do extrato. Escolher a conta para registrar a saída no financeiro. Pagamentos antigos mantêm o comportamento original. Estornar o registro com movimento financeiro também estorna o débito.

## Fechamento mensal

A posição mensal reconstrói cada venda na abertura e no fim do mês usando a data de confirmação, cancelamento, revisões, baixas e estornos. Considerar uma baixa somente quando já registrada e efetiva. A diferença líquida por venda compõe as liberações e reduções. Subtrair os pagamentos líquidos registrados no período. Carregar saldo positivo ou negativo para o mês seguinte. Uma alteração posterior aparece como variação no mês do registro.

O mês corrente admite prévia. Fechar somente meses encerrados. Preservar um registro imutável por parceiro e competência com operador, data, totais e movimentos por venda. A ação não paga comissões e não bloqueia lançamentos futuros.

## Atualização

Aplicar commissions 0011 e finance 0018 após sales 0035 em PostgreSQL. Não reverter as migrações em base com novos registros. Validar em cópia da base antes da implantação.
