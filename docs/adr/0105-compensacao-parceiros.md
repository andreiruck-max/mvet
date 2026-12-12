# Compensação de parceiros e vínculo financeiro

A apuração usa o livro imutável da ADR 0036 e a base da ADR 0059. O recálculo grava a comissão na venda original. O comando guarda as alíquotas e a variação do imposto. O relatório agrupa os eventos pelo comando e ordena pelo dia efetivo e pelo identificador do comando. Correções sem recebimento aparecem como mudança de previsão, com liberação zero. A baixa posterior preserva a competência econômica.

A classificação de comissão em finanças é genérica. A associação explícita TitleLink conserva título, parceiro, usuário, data e motivo. A migração é aditiva. A revisão tributária em lote reconcilia cada parceiro após a última venda, sob o mesmo bloqueio transacional. O novo principal é a parte liquidada mais o saldo disponível. Saldo zero com principal já pago encerra o título pelo liquidado. Sem baixa, cancela-se o título zerado com auditoria.

Uma baixa vinculada registra o pagamento no livro com chave derivada da operação. O estorno financeiro registra a contrapartida. Falha de autorização, data ou saldo reverte a transação inteira. Os lançamentos bancários pertencem exclusivamente ao Financeiro. A classificação já apropriada preserva o reconhecimento único na DRE.

No laboratório 3.0 o módulo de vendas e o livro de comissões operam com a empresa 1. O vínculo valida a titularidade no PostgreSQL e no serviço. A Agro e o consolidado continuam fora da operação de comissões até a habilitação dos respectivos documentos de venda.
