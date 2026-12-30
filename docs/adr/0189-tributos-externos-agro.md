# ADR 0189 — Obrigações fiscais externas da Agro

## Decisão

Aproveitar o vínculo imutável PurchaseTaxObligation. O operador autorizado
registra separadamente ST e DIFAL externos após confirmar a compra. Cada
tributo admite um único título por compra. Não criar títulos por leitura,
importação, recebimento físico ou emissão do relatório.

O valor vem exclusivamente da soma dos respectivos campos dos itens.
ST incluída na NF não entra novamente. A parcela do fornecedor não muda.
Como o custo já foi apropriado no item, a obrigação é patrimonial e o
pagamento não apropria outra despesa. A conta, a compra, o título e a
baixa pertencem à Agro. Repetir a solicitação com os mesmos parâmetros
retorna o título existente. Em caso de divergência ou título cancelado,
o histórico é preservado e a nova emissão fica bloqueada.

## Integridade e recuperação

Finance 0024 depende de purchases 0025. A validação diferida exige vínculo
na mesma transação e confere empresa, data, valor e status da compra. A baixa
exige origem válida e saldo disponível. O cancelamento da compra não pode
deixar títulos fiscais abertos. Primeiro estornar as baixas e depois cancelar
os títulos, sempre com motivo. Não desvincular lançamentos.

A reversão da migration é bloqueada enquanto houver títulos fiscais da Agro,
inclusive cancelados. Testar em cópia isolada antes de autorizar qualquer
alteração de infraestrutura. Preservar o histórico ao recuperar uma cópia.

## Evidências

ManualPurchaseTests.test_tax_independent e test_tax_guards exercitam
repetição, parâmetros conflitantes, permissões, versões, conta de outra
empresa, título órfão, baixa parcial, estorno e cancelamento. Os valores
de teste são fictícios. A homologação operacional permanece separada.
