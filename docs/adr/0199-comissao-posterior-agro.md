# 0199 — Primeiro plano da Agro após confirmação

## Decisão

Aceitar o primeiro plano de uma venda confirmada da Agro por meio das rotas
agro_commission_new e agro_commission_sale. A referência é a criação de
planos em apps/commissions/services.py na main auditada. Na Agro valem
as ADRs 0183 a 0186 e 0197. Não criar uma segunda origem de recebimentos.

O envio assinado identifica o usuário, venda, versão, chave da solicitação
e revisão dos cadastros. Validar novamente empresa, gestão e versões sob
bloqueio do domínio. A regra manual fica restrita à venda, fora do padrão
do canal. O vínculo, a alteração auditada do custo, a eventual atualização
do título de comissão e a auditoria pertencem à mesma transação. A repetição
idêntica retorna o mesmo plano. Duas tentativas distintas não podem criar
duas obrigações.

A data de registro decide se o plano participa do fechamento. Para medir o
principal do mês, descontar o que já havia sido recebido antes da competência,
mesmo se ainda não havia um plano. Para o saldo anterior de comissão, só
participam os planos existentes naquele corte. Consultas e exportações
respeitam a permissão de vendas para identificar clientes.

## Migração e recuperação

A migration commissions 0015 adiciona campos opcionais de identificação,
horário, cliente e parcelas ao plano, com restrição de preenchimento conjunto
e chave única. Os planos anteriores continuam usando a confirmação e as
parcelas da venda. Nenhum movimento é reproduzido. A captura da Mercadovet
não gera planos locais da Agro. Depois do primeiro vínculo posterior, a
reversão de esquema perderia os dados da condição inicial. Preservar a
base e restaurar uma cópia compatível em ambiente isolado antes de qualquer
retorno de versão.
