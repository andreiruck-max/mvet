# 0131 — Despesas da Agro e consulta do caixa por empresa

## Escopo

A Agro registra obrigações próprias no mesmo livro da Mercadovet. O contexto da sessão e a empresa da rota precisam coincidir. Novos formulários da Agro exigem uma única identificação da empresa no envio. A tela de Grupo é somente leitura e exige consulta financeira e autorização de Grupo nos dois CNPJs.

## Competência e pagamento

A despesa mantém a competência, a categoria e a regra vigentes no registro. A categoria manual prevalece sobre as regras da empresa. O vencimento pertence ao título. A depreciação segue a ADR 0037, com competência e sem título. A DRE considera a despesa uma vez. Encargos seguem a data do movimento, com sinal contrário no estorno. O principal baixado reduz a obrigação.

As ocorrências mensais seguem a prévia da ADR 0046. A categoria manual é mantida e as regras automáticas são avaliadas novamente. Mudança de dados ou regra invalida uma prévia que produziria outro lançamento. A revisão de uma despesa preserva pagamentos e exige o perfil master para alterar a obrigação. Antes de cancelar, estorne as baixas.

O lote de pagamentos exige consulta financeira, operação de despesas, operação financeira e permissão para pagar. A prévia assinada vincula operador, empresa, títulos, revisões, saldos, conta e data. Cada parcela de compra entra uma vez pelo saldo integral devido ao fornecedor, mesmo que vários itens de consumo tenham sido selecionados. A confirmação é atômica. A repetição da mesma confirmação reutiliza as operações.

## Integridade

As migrações expenses 0010 e finance 0019 preservam os vínculos compostos entre empresa, categoria e título, acrescentam as chaves para recorrência, revisão e conta prevista e impedem trocar o proprietário. O banco verifica natureza e origem, valor, documento e cancelamento. O título é inserido primeiro, por isso a verificação da despesa correspondente ocorre no fim da transação. A baixa exige despesa ativa e saldo suficiente. A migração reversa exige que a base ainda seja compatível com as restrições anteriores.

## Caixa

A visão inicial soma os saldos de abertura e movimentos confirmados das contas ativas na data efetiva. A ADR 0058 vale para baixas futuras. No modo previsto da Agro, somente o saldo em aberto de cada título entra na projeção. As devoluções ativas vinculadas ao recebível reduzem o saldo previsto. Valores sem conta definida ou com conta prevista inativa ficam no total da empresa. As contas individuais mostram apenas valores atribuídos a elas.

O Grupo exibe o realizado por dia e por empresa e soma os saldos. O pagamento interempresa da Agro não cria recebimento automático na Mercadovet. Os títulos em aberto ficam fora da visão de Grupo. A tela não executa pagamentos bancários externos nem acessa o Bling.
