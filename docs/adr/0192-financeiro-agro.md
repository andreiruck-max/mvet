# 0192 — Financeiro da Agro e proteção do histórico

Decisão de 30/12/2026. Etapa 7, PR #288 sobre develop/mvet-3.0.
Referência do 2.0 em 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.

## Titular e autorização

O contexto da sessão determina a empresa, inclusive na API diária. O Grupo
só consulta disponibilidades por CNPJ e o total das empresas autorizadas.
As novas ações da Agro conferem a empresa do formulário, a permissão da
operação e o titular dos registros recuperados. Os serviços financeiros
mantêm o bloqueio transacional do domínio, a revisão do título e a chave
de envio. Um lançamento direto cria e baixa uma única obrigação dentro da
mesma transação. O estorno fecha o título auxiliar sem saldo previsto.

O administrador pode reclassificar títulos sem refazer baixas nem mudar
valores do documento de origem. Comissões vinculadas permanecem protegidas.
A revisão registra responsável, motivo e campos anteriores e posteriores.
O vencimento do título não altera o documento fiscal. Vendas parceladas
mantêm sua renegociação específica e a NF interempresa mantém a evidência
fiscal. As classificações de liquidação de valores já apropriados são
neutras quanto ao principal na DRE. Multas usam o campo de acréscimos,
com motivo obrigatório como no 2.0. Permanecem as regras de juros e descontos.

## Banco e reversão

A migration finance.0025 amplia as classificações, preserva a validação de
origem na criação e requer revisão auditada na troca de classificação.
A alteração da função de compra mista verifica a definição anterior.
O cancelamento individual exige parcela ativa, motivo, título sem baixa
e mesma empresa. Duas verificações diferidas no PostgreSQL exigem
a correspondência entre parcela e título ao fechar a transação.
Cancelar a parcela não estorna a entrada física nem as outras parcelas.
O cancelamento posterior da compra ainda exige o estorno das baixas.

Antes de retornar a 0024, preservar o histórico e conferir se o estado é
compatível com as restrições antigas. A reversão bloqueia classificações
novas e parcelas canceladas em compras ativas. Usar cópia isolada do
backup anterior quando houver registros incompatíveis. Não apagar
lançamentos para viabilizar o retorno.

## Conferência

O extrato filtrado usa o saldo da conta inteira. A visão projetada usa
somente o principal em aberto, líquido de devoluções e por vencimento
efetivo. A conta específica exclui valores sem alocação. O relatório de
classificação discrimina baixas líquidas e pendências. A listagem de
títulos mantém uma linha por obrigação e informa o próximo vencimento.
O calendário de cobrança detalha as parcelas. O padrão continua realizado.

Ver testes e pendências na matriz de paridade. Esta entrega não estabelece
conexão bancária, replicação ou autorização para acessar dados reais.
