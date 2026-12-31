# 0194 — DRE e relatórios por empresa

Decisão de 31/12/2026. Etapa 9, PR #290, base bc30f5c1. Complementa as ADRs
0030 e 0124. A referência do 2.0 é 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.

## DRE individual

A empresa vem da sessão autenticada. A rota da Agro valida a permissão
para a empresa e usa a mesma projeção de competência da Mercadovet.
A tela compara meses e acumulado. O filtro de canal limita a análise à
contribuição das vendas, sem distribuir despesas ou resultado financeiro
por um critério arbitrário. Mantemos a apresentação de margens do 2.0.

A abertura de origens continua restrita ao administrador. O identificador
assinado vincula a seleção à empresa, ao intervalo, ao canal e à linha.
Reabrir a DRE para renovar links antigos. A assinatura não concede acesso
ao documento. Cada destino volta a verificar a autorização. As origens
de EBITDA e resultado acumulam parcelas com os respectivos sinais.
A operação financeira mostra juros e estorno, e o título identifica a
competência. A consulta não liquida títulos nem gera lançamentos.

O mesmo seletor de variações atende ao total e à abertura. Na Agro, o custo
já considerado nas regularizações internas não pode retornar como uma
segunda variação. As regras de eliminação do Grupo e a preservação dos
tributos de terceiros continuam na projeção gerencial. O Grupo não adquire
permissão de acessar a API ou o detalhamento de uma empresa individual.

## Relatórios e arquivos

- A planilha por canal complementa a visão por cliente e SKU da Agro. Os
  cartões resumem o período da empresa. Como no 2.0, a exportação geral
  inclui todos os canais. A consulta com scope=channel limita ao canal.
  A seleção valida a titularidade mesmo antes de montar o arquivo geral.
- A consulta por competência de despesas apresenta categorias e total.
  A lista mantém a exportação analítica. Compras a pagar usam as parcelas
  vigentes, inclusive após renegociação, com resumos por mês e fornecedor.
- Os links gerados para DRE, vendas, despesas e compras a pagar informam
  a empresa exibida. A troca de contexto exige reabrir o relatório.
  O servidor sempre determina o emissor, valida consulta e exportação e
  aplica as permissões sobre custos e margens. PDF e Excel identificam
  a empresa e o CNPJ. O azul é #1B1C4A, o verde é #14532D e o grafite do
  Grupo continua #334155. Não há nova modalidade CSV nessas telas.
- A DRE exportada totaliza o período selecionado. A comparação mensal
  permanece na tela, como na referência. Os limites de volume continuam
  explícitos, sem truncar a seleção por página.

## Verificação e limites

Testar abertura, soma, troca de sessão, filtros adulterados, canais externos,
permissões de leitura e exportação, caixa, renegociação e estorno em base
sintética. Conferir a navegação no Chromium e repetir o ensaio histórico
e o de captura na integração contínua. Não há migration nesta entrega.
A conferência de totais em cópia do banco real depende de autorização.
