# ADR 0200 — Apuração mensal da Agro e acesso por perfil

## Decisão

Usar a mesma reconstrução no fechamento individual, no painel mensal e na
linha da Agro no Grupo. O corte leva em conta registro, efetivação,
estornos, revisões, vínculo posterior à venda e pagamentos do parceiro.
O livro determina o saldo inicial. Para a competência já fechada prevalece
o documento imutável daquele parceiro. Nos demais casos calcular uma
prévia em lote, com bloqueio de domínio durante a leitura.

Separar valores a pagar e a compensar antes de somar as posições. Se um
comissionado tem R$ 10 a receber e outro deve R$ 3, o painel mostra R$ 10
a pagar e R$ 3 a compensar. As empresas também continuam segregadas.
A competência e o filtro de situação se aplicam à tabela, aos indicadores e
aos arquivos. Apenas a tabela em tela é paginada.

## Permissões e efeitos

A gestão abre a carteira da Agro e os demonstrativos individuais. A consulta
pessoal exige perfil ativo e permissão na Agro mesmo quando o usuário tem
as duas funções. A seleção pessoal não aceita identificador de parceiro.
O resumo pessoal não inclui clientes, principal recebido, custos, dados
bancários ou motivos de pagamento. Exportações geram apenas auditoria.

O lançamento e o estorno de recebimentos permanecem no Financeiro. Um
título de comissão em aberto impede a troca de categoria. Parceiros legados
com título vinculado e sem perfil podem completar o cadastro mantendo a base
de lucro. Após a conciliação, a troca de categoria preserva os contratos
vigentes. Permanecem as decisões das ADRs 0183, 0184, 0185, 0186 e 0197.
O pagamento do parceiro não é dividido artificialmente entre vendas.

## Recuperação

Sem migration ou transformação do histórico. A reversão desta entrega limita
a navegação e a verificação de categoria. Conservar os fechamentos, vínculos,
registros de auditoria e baixas já gravados. A sincronização da Mercadovet
não escreve na carteira da Agro.
