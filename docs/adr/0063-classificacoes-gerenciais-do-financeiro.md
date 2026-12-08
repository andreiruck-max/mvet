# ADR 0063 — Classificações gerenciais do financeiro
30/11/2026 · Aceito para o MVet 2.0.

## Decisão

O título identifica a obrigação, a operação de baixa registra o principal, juros e desconto, e o lançamento na conta registra o caixa efetivo. Compras, vendas e despesas continuam responsáveis pela apropriação econômica. Manter a lista explícita de títulos que afetam a DRE (ADR 0013). As oito classificações adicionadas não reconhecem resultado pelo principal.

Títulos manuais exigem classificação explícita. Operacional permanece uma categoria interna, admitida em obrigações geradas pela origem. A natureza operacional do módulo Despesas classifica o novo título como Operacional. Registros existentes preservam sua classificação até decisão individual do administrador. Alteração exclusiva de classificação usa a revisão imutável do título, inclusive para títulos de despesas e títulos encerrados. A exceção do trigger limita-se à classificação e à revisão, com conferência de antes e depois.

Na apuração de caixa, contabilizar os lançamentos bancários com sinal pela direção do título e pela data efetiva, incluindo estornos na data própria. Separar os valores efetivos do principal pendente. Apurar valor comercial e base de comissão separadamente, preservando os termos históricos.
