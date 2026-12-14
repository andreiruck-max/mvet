# 0113 — Uso e consumo em compras da Agro

Aplicar a separação da ADR 0025 às compras normais da Agro. O operador com acesso a compras e despesas define o destino das linhas na criação do rascunho. Para consumo, exigir uma categoria da proprietária e competência a partir do corte da compradora. Preservar os valores da nota. O item sem estoque permanece na compra, sem cadastro de produto nem documento de despesa duplicado. A confirmação reconhece a competência e mantém um título por parcela.

O relatório parte das linhas sem estoque de compras confirmadas ou recebidas. Usa a composição devida ao fornecedor para ratear as parcelas e pagamentos, excluindo o frete externo. Notas só de consumo permanecem confirmadas sem movimento físico. Recebimentos e estornos de notas mistas operam apenas sobre itens de estoque.

A migração 0016 de Financeiro amplia as classificações dos títulos de compra e valida o vínculo das obrigações com a compra. Ajusta a verificação de recebimento para contar somente mercadorias. Ensaiar em cópia antes de aplicar em operação. Depois de registrar títulos de consumo ou mistos, o esquema anterior é incompatível. Preservar o histórico e avaliar restauração em ambiente separado.
