# Paridade funcional do MVet 3.0

Main auditada em 02/01/2027 — `fa805778e30b352166cd33e92fe073a2738119fb`

O ensaio da ADR 0138 verifica o transporte com tabelas sintéticas. Não certifica a migração do ERP.

## Revisão de 27/12/2026

Sem avanço da main desde a revisão anterior. Repostos os testes de vendedor explícito em lançamento manual e por nota Bling do #209. O verificador lê a matriz do commit de destino e exige uma única referência completa. O ensaio histórico inclui a main auditada, além das versões anteriores. Paridade da Agro e sincronização contínua ainda em validação.

## Revisão incremental desde `2fe7b1a5653f5965907e0e8e7e10cf99541c034b`

A revisão dos 14 commits da main abrange os cinco conjuntos abaixo. Os registros de pendências nas seções antigas representam a situação na data de cada auditoria.

| Origem 2.0 e commit de integração | Situação no 3.0 |
| --- | --- |
| #194 · `3b674938a4b853d39338c92f74b831bedb20ca04` | Identificação do fornecedor, parcela e estornos já presentes no detalhe do extrato e no caixa. Cobertura em finance.test_statement_detail. |
| #207 · `45021bc695048153f2ac788bde959bf2ba8abf61` | Apuração líquida, compensações e histórico preservados. O #227 reutiliza o fechamento e o restringe ao titular. |
| #151 · `91947caa0f46e29164601502043fb9419d927a69` | #224 · `af0a898e09bc2dd31eb448eaefdffc5e08e504d3` e #226 · `3952c199a26e1a3e0befb6f2ef851fd9813bb701`. Consulta horária por conexão e painel de leitura do Grupo. |
| #225 · `0b1af88a8425eeb3ced356dddeded60c3e32a8b4` | #227. Pagamento, completo e auditoria, PDF e Excel, opções de parcelas, produtos e revisões. ADR 0137. |
| #209 · `1f5bdaacc3941f3f66323458bb2a3999cedca4dd` | Automação sobre lucro e opção de valor manual já presentes nos formulários e serviços. O #227 preserva o cálculo por empresa. |

## Operação e isolamento

A atualização de todas as contas é restrita à empresa selecionada. A rotina verifica a fila a cada minuto e aplica o intervalo de uma hora por vínculo. Revalida o usuário, a empresa e a conexão, evita pedidos concorrentes e retoma a primeira lacuna. Em limitação da API, a espera vale para a conexão atingida. A publicação só substitui o espelho após concluir as páginas de lançamentos e exclusões. A falha conserva a última publicação. O Grupo identifica titular, conta, situação e última consulta sem oferecer baixa ou atualização cruzada. Igualdade de saldo não certifica os movimentos individuais.

O #223 · `29d0902426f161750324823b9d05590fdf0f674e` incorpora os recebimentos em lote da Agro. A Mercadovet usa o livro de comissões e a Agro usa o fechamento mensal do parceiro. Na Agro, a variação contratual após revisão fiscal pode diferir do efeito liberado por recebimento parcial. A previsão contratual não equivale a um título financeiro. A consulta gerencial exige autorização nos dois CNPJs e não compensa saldos entre empresas. A identificação vem do cadastro da empresa. Conferir razão social e CNPJ antes de enviar documentos. CNPJ ausente é sinalizado.

## Verificações em laboratório

- PostgreSQL com dados sintéticos e conexões externas bloqueadas. Os 26 testes bancários passaram, inclusive fila dupla, revogação de acesso, falhas de comunicação, recuperação de histórico e carteira de 600 movimentos.
- Comparação direta das tabelas dos três modelos da Mercadovet com a projeção da main na mesma base sintética com pagamento de R$ 43,88 e duas revisões fiscais. Valores e linhas coincidiram. O conjunto de 50 testes de comparação, vendas da Agro e relatórios passou.
- Conferência visual dos PDFs com o modelo de referência. Cabeçalho por titular, fechamento inicial e ajustes agrupados. Azul #1B1C4A, verde #14532D e grafite #334155 na interface consolidada. Na Agro, após recebimento de metade da venda, a redução contratual de R$ 0,20 gerou débito de R$ 0,10. O teste verificou também a ocultação de alíquotas sem permissão.
- A regressão usa PostgreSQL e as suítes de navegador em execução separada. Resultados remotos de migração histórica, laboratório e testes ficam vinculados aos PRs. Nenhum teste exige credenciais reais.

## Próxima etapa

Validar em homologação a correspondência de lotes com créditos agrupados do extrato sem presumir vínculo pelo valor. Reavaliar o reparcelamento com mudança de quantidade e valor após definir a alocação de estornos. A proposta antiga #96 para impostos de compras tem cobertura funcional na ADR 0095 e nos testes de importação por NCM. Não reaplicar a migração antiga sobre o esquema multiempresa. Produção, credenciais reais e migração operacional ficam fora desta entrega.

## Financeiro da Agro até a ADR 0134

A conciliação diária por conexão da Agro está na ADR 0132. A agenda de cobrança separa vencimentos, reservas de principal e devoluções (ADR 0133). A comparação entre vencimentos contratuais e vigentes, inclusive no Excel e no PDF, acompanha a renegociação de prazos (ADR 0134). Mudanças de valor e quantidade de parcelas ficam fora do acordo.

Para homologar, confira uma venda de R$ 100 com parcelas de R$ 35 e R$ 65. Registre uma baixa futura de R$ 10 na primeira. Após prorrogar apenas essa parcela, o filtro de prorrogações deve mostrar R$ 25 e a agenda completa R$ 90. O caixa realizado reconhece R$ 10 na data da baixa. O saldo previsto de R$ 25 muda de data uma única vez. Estorne a baixa e confira R$ 35 na data renegociada. Consulte as versões no histórico da venda. As posições abaixo são históricas.

## Posição após a PR #218 e a ADR 0131

As etapas de vendas, DRE, comissões, devoluções e fechamento da Agro estão registradas nas ADRs 0125 a 0130. A ADR 0131 amplia o financeiro da Agro com despesas por competência, recorrência, regras, baixa em lote e caixa diário. O Grupo consulta o realizado por empresa e a soma dos saldos. A consulta financeira por conta continua no contexto individual.

A cobertura está em `expenses.test_agro_manual`, `expenses.test_browser`, `integrations.test_agro_review` e `sales.test_agro_manual`. A conciliação pela conexão bancária da Agro e a homologação com dados representativos permanecem pendentes. As comparações seguintes são históricas.

## Compras externas após a PR #192

A Agro permite vincular itens sem correspondência por SKU antes de salvar o rascunho. A Agro confirma compras normais de estoque pelo Bling e gera títulos por parcela. A consulta, a baixa e o estorno ficam no contexto da Agro. A suíte integrations.test_agro_review cobre reenvio, autorização, revisão, erro na segunda parcela, baixa parcial e estorno. O recebimento integral utiliza o custo local da Agro. Os testes conferem o saldo compartilhado, o custo ponderado e o pagamento posterior. O cancelamento exige parcelas sem liquidação e, quando há recebimento, reverte o custo da Agro após validar a sequência dos movimentos. Bonificações externas seguem a ADR 0025, inclusive o cancelamento sem obrigação financeira. A Agro separa itens de uso e consumo por competência, com relatório próprio, e recebe apenas as mercadorias das notas mistas. A DRE da Agro foi entregue em etapa posterior.

## Revisão da versão operacional após a PR #188

Comparação com o 3.0 em `059d4c9` (#191). O levantamento encontrou 40 commits exclusivos do 2.0 e 222 do 3.0. Dos 425 caminhos alterados desde o ancestral, 63 têm conteúdo final igual, 286 mudaram só no 3.0, 65 em ambas as linhas e 11 só no 2.0. Os 11 incluem seis documentos, três migrations de compras reconhecidas por `migration_compat.py`, um teste de navegador da DRE e os estilos da apuração mensal. A contagem não mede equivalência funcional.

| Área | Resultado da comparação e validação | Lacuna restante |
|---|---|---|
| Compras da Mercadovet | O teste de quatro parcelas da versão 2.0 reproduziu erro ao cancelar a compra após cancelar uma parcela. A rotina agora atualiza apenas parcelas pendentes da compradora. | Validar operação com cópia representativa antes da migração. |
| Comissão sobre lucro | A compensação e o vínculo financeiro da #186 foram adaptados na #187. Os estilos de linhas, parcelas e fechamento do parceiro foram recuperados e testados no navegador. | A Agro depende da venda e da comissão próprias. |
| DRE e extrato Bling | Restaurados testes de colunas mensais, troca de conta com período preservado e atualização do saldo ao abrir o extrato. | A conciliação por conexão da Agro permanece pendente. A #151 segue fora da main auditada. |
| Entrada pelo Bling | A precisão fiscal da #188 consta na #189. Na Agro é possível editar depósito, frete externo, conta prevista, observações e parcelas do rascunho. | Faltam vínculo manual, notas mistas, bonificações e cancelamento da Agro. |
| Venda e estoque | A Agro consulta a NF de saída, vincula códigos de produtos por conexão e permite ignorar ou reabrir notas. A regularização entre empresas tem fluxo próprio. | Faltam lançamento comercial da venda Agro e cobertura dos fluxos de estoque por CNPJ. |
| Migração | Ensaio isolado da #188 para esta versão preservou 85 modelos e os indicadores e exportações avaliados. O CI passa a ensaiar também essa origem, mantendo a #150. | Sincronização incremental 2.0 → 3.0 com dados simultâneos da Agro e homologação com dados reais pendentes. |

As seções abaixo registram etapas históricas. Em caso de mudança de situação, vale a revisão acima.

Referência inicial do 3.0 em 07/12/2026: `135b67f889a49335e0305d5eb4d434ead49da0ec`. Ancestral comum: `dc18da94a32a77642174ed15a11b1939cc00894d`. O inventário inclui merges: 35 commits exclusivos da main e 180 do 3.0. Comparando os três snapshots por caminho e conteúdo, 65 caminhos mudaram somente na main, 261 somente no 3.0, 53 em ambos e dois chegaram ao mesmo conteúdo. Igualdade de arquivo não certifica o comportamento integrado.

## 13/12/2026 — Precisão fiscal de entrada

O 3.0 adota a mesma normalização, consulta específica e fila de erros do 2.0. Pendências pertencem à conexão do CNPJ ativo. A nova migration 0013 é compartilhada com a linha operacional e converge com 0016 em 0017. A comparação de itens ao reutilizar XML anterior considera o preço fiscal original. Permanecem os bloqueios do comprador divergente e as restrições de conferência da Agro.

## Matriz de acompanhamento

A coluna de evidência aponta o teste existente ou a verificação de aceite ainda necessária. A situação se refere ao conjunto de comportamentos da linha. A equivalência da Mercadovet não libera o fluxo para a Agro. Atribuir uma PR de destino e atualizar o estado na integração de cada lote.

| Funcionalidade | PR 2.0 | Situação no 3.0 | Adaptação por empresa | Dependência | PR 3.0 | Teste ou evidência | Integração |
|---|---|---|---|---|---|---|---|
| Saldo de hoje e detalhes em modal | #91 | Parcialmente incorporada | Caixa restrito às contas próprias | Livro bancário | Ancestral comum; #167–170 | finance.test_cash_cards; conferir navegação nos três contextos | Mercadovet presente; Agro dispõe de extrato próprio |
| Extrato Bling com situação vazia | #92 | Implementada de maneira equivalente na Mercadovet | Fase da consulta identifica exclusões | Conexão da empresa | dc18da94 | integrations.test_bank cobre fase vazia, excluída e conflito | Transporte simulado; segunda conexão pendente |
| Ações em modal, saldo Bling, retiradas e valor da venda na comissão | #93 | Parcialmente incorporada | Filtrar conta, operação, retirada e parceiro | Categorias e modal | #173 e #175 | Conferir relatório WITHDRAWAL, autorização e demonstrativo | Integrada para Mercadovet; falta aceite dos demais contextos |
| Tributos por item/NCM e cancelamento individual | #97 | Parcialmente incorporada | Titularidade da compra e da obrigação fiscal | Compras 0011/0012 no 3.0 | #173 e #176 | purchases.test_item_acquisition; comparar cancelamento individual e vínculos | Integrada para Mercadovet; falta aceite dos demais contextos |
| DRE mensal, conferência e recebimento direto | #98 | Parcialmente incorporada | Preservar origem, revisão e CMV | DRE e compras | #175 | purchases.test_confirm_receive; comparar colunas mensais e popup | Integrada para Mercadovet; falta aceite dos demais contextos |
| Classificações gerenciais e demonstrativo do parceiro | #143 | Parcialmente incorporada | Revisão e consultas restritas ao proprietário | Proteção SQL de títulos | #173 e #175 | Comparar finance.test_classifications e commissions.test_profit da main | Integrada para Mercadovet; falta aceite dos demais contextos |
| Apuração e fechamento do parceiro | #144 | Parcialmente incorporada | Apuração e obrigação por CNPJ | #143 | #175 | Fechamento por período e reenvio sem duplicação | Integrada para Mercadovet; falta aceite dos demais contextos |
| Blocos de recebidas e pendentes | #145 | Parcialmente incorporada | Restringir vendas e recebimentos | #144 | #175 | Venda antiga, recebimento parcial e ordenação por data | Integrada para Mercadovet; falta aceite dos demais contextos |
| Ordenação, filtros e exportação | #146 | Parcialmente incorporada | Exportação usa a seleção empresarial da tela | #145 | #175 | Comparar linhas e totais do XLSX/PDF por filtro | Integrada para Mercadovet; falta aceite dos demais contextos |
| Baixa no vencimento, previsão diária e comissões | #147 | Parcialmente incorporada | Segregar conta e título, inclusive no agendador | Livro financeiro | #173 e #175 | finance.test_due_payments; comparar dia do vencimento e reexecução | Integrada para Mercadovet; falta aceite dos demais contextos |
| Seleção pelo mês de recebimento | #148 | Parcialmente incorporada | Selecionar recebimentos da empresa no período | #144–147 | #175 | Venda anterior, parcela no mês e exclusão de pagamentos anteriores | Integrada para Mercadovet; falta aceite dos demais contextos |
| Venda e comissão em cada mês com recebimento | #149 | Parcialmente incorporada | Preservar parcela e histórico do parceiro | #148 | #175 | Mesma venda em dois meses, saldo futuro e estorno | Integrada para Mercadovet; falta aceite dos demais contextos |
| Consumo na página Despesas, categoria e competência | #150 | Parcialmente incorporada | Categoria, item, revisão e título da compradora | Compra 0010 da main e plano por empresa | #174 e #176 | expenses.test_purchase_expenses da main; comparar DRE, baixa conjunta e compra mista | Integrada para Mercadovet; falta aceite dos demais contextos |
| Saldo Bling e carteiras de alto volume | #151 | Pendente | Cursor, conta e execução por conexão | Merge e validação na main | — | PR aberta em 07/12; validar histórico de alto volume com transporte simulado | Aguardar origem |

## Migrations e histórico na revisão inicial

Cinco arquivos da main estão ausentes pelo nome completo. Os dois de Financeiro alteram escolhas e a função PostgreSQL que protege o título. Em Compras, a 0008 adiciona componentes fiscais por item e cria o vínculo da obrigação fiscal; a 0009 introduz a conferência tributária e uma constraint; a 0010 acrescenta competência por item e classificação revisada. No 3.0 a 0011 de Compras já cria componentes e a constraint, e a 0012 fiscal cria o vínculo com titularidade e chaves compostas. Aplicar as duas sequências de DDL em série duplicaria colunas e tabelas. A numeração sozinha não identifica equivalência.

O aceite exige três origens testadas em PostgreSQL: instalação vazia, cópia sintética do laboratório 3.0 existente e cópia sintética da main com registros históricos. Para a atualização unidirecional posterior, comparar também duas importações do mesmo lote e uma atualização incremental enquanto existem registros Agro. Preservar IDs, referências, auditorias e DRE por período. A confirmação de compra/venda e a baixa de títulos são efeitos de negócio e não devem ser repetidos pela migração. Nenhum desses quatro caminhos de migração histórica está homologado por esta auditoria.

## Acompanhamento

Atualize as referências locais com `git fetch origin main:refs/remotes/origin/main develop/mvet-3.0:refs/remotes/origin/develop/mvet-3.0`. Execute `python scripts/audit_parity.py --develop origin/develop/mvet-3.0 --check`. O JSON contém cada commit exclusivo, os caminhos alterados, o estado relativo ao ancestral e todas as migrations exclusivas da main. A checagem retorna erro quando o SHA da main muda. Revisar os deltas, identificar as PRs correspondentes e registrar evidência funcional antes de atualizar o SHA.

Divergências previstas: propriedade e custo por CNPJ, filial Agro isolada, transferência de propriedade sem aumentar o físico e ajuste de CMV no mês da venda. A equivalência do grupo depende da eliminação explícita das operações internas. Homologação operacional e integração externa seguem separadas dos testes sintéticos.

### Lote financeiro da Mercadovet

Origem #93, #97, #143 e #147. O lote inclui revisão de categoria, bloqueio de lançamento operacional manual, retiradas, classificação do caixa e exportação, popup bancário, cancelamento individual e baixa no vencimento. Os seletores do caixa, relatório de retiradas e lista de contas Bling da Mercadovet restringem a empresa. O grafo do Financeiro conserva as duas migrations históricas da main e une as folhas com uma migration sem DDL. A reconciliação de Compras e a homologação histórica completa permanecem pendentes. A cobertura específica inclui finance.test_classifications, finance.test_withdrawals, finance.test_due_payments e purchases.test_agro_invoices.

### Compras de consumo e competência

Portagem da #150 na Mercadovet. As linhas de consumo herdam o CNPJ da compra. A revisão liga o item e a categoria à mesma empresa por chaves compostas no PostgreSQL. O relatório de despesas e a DRE compartilham o seletor de competência; o pagamento individual ou em lote usa os títulos originais. A migration 0018 representa a estrutura de consumo no grafo 3.0. Esta migration sozinha não habilita migrar uma cópia da main em cima de um banco já populado.

### Apuração por recebimento e DRE mensal

Origem #93, #98 e #143–149. A apuração mensal do parceiro da Mercadovet seleciona por data efetiva de recebimento, inclui vendas anteriores, separa saldo e comissão e oferece ordenação e exportação. A apresentação de custos exige as permissões correspondentes. A DRE mensal chama o cálculo gerencial do 3.0 para cada coluna e conserva a regra de CMV por competência. Cobertura específica em commissions.test_profit, commissions.test_exports e reporting.test_monthly_dre. A operação da Agro e a eliminação interempresa no consolidado têm aceite próprio.

### Ensaio de migração sobre uma cópia sintética

Origem `bb44562` (main até #150). As migrations compatíveis de Compras reaproveitam as estruturas fiscais e de competência somente quando há registro completo das três migrations de origem. Conferem tipo, nulabilidade e chaves dos modelos reaproveitados, validam as constraints empresariais e atribuem as obrigações e revisões históricas à Mercadovet. O campo histórico de conferência tributária conserva seu valor. O caminho padrão de instalação nova continua criando as estruturas; o laboratório que já aplicou as migrations do 3.0 usa o mecanismo de substituição do Django. A reversão de uma cópia histórica usa o seu checkpoint.

O workflow Historical migration executa a main auditada, cria venda, compra de consumo, ST externa, revisão de competência, recebimento, pagamento e comissão sintéticos, registra hashes com check_company_history e executa as migrations do 3.0 na cópia. No primeiro ensaio PostgreSQL 16, a comparação preservou o histórico de 83 modelos, com o mesmo resultado na DRE, caixa, parceiro e exportações de títulos, despesas e fluxo. A segunda aplicação das migrations não encontrou trabalho pendente. A exceção de cadastro aceita a criação da empresa Agro e de permissões Django posteriores ao maior ID original; as linhas históricas continuam sujeitas a hash. Há também uma atualização separada do laboratório anterior com saldo próprio na Agro. Este ensaio não prova repetição de cargas incrementais nem conciliação com a operação real.

### Identidade do contexto

O seletor determina o nome e a cor em cabeçalhos, navegação, formulários e modais. Mercadovet usa #1B1C4A, MVet Agro usa #14532D e Grupo MVet usa #334155. A consulta empresarial de contas a pagar usa a mesma base visual.

### Conferência fiscal de compras

O cenário Chromium dos PRs #97 e #98 importa uma nota sintética de R$ 110 com IPI de R$ 10 e ST externa de R$ 20 por NCM, verifica o custo de R$ 130, confirma o compromisso e cancela uma parcela. A conferência mantém a identificação da compradora e o comprovante do crédito por item. A tela da compra mostra a categoria corrigida da despesa de consumo. O cenário passou em PostgreSQL 16 e Chromium.

A comparação da base sintética inclui contagem de produtos e, por SKU e depósito, quantidade, valor e custo médio. Compara cabeçalhos, linhas e totais dos conjuntos usados nas exportações de caixa, títulos, despesas, vendas, compras, estoque, DRE e faturamento por canal. Os oito conjuntos coincidiram após a migração em PostgreSQL 16.

### Revisão após a integração das PRs #173 a #179

Na referência 3.0 8ad09a9, a main bb44562 tinha 35 commits exclusivos e o 3.0 tinha 199. As sete PRs passaram em PostgreSQL, Docker e atualizador Windows. O ensaio histórico passou nas PRs #176–179. A #151 permanece aberta na main. A #96 continua aberta no 3.0; o teste integrations.test_purchase_entry_taxes já confere o total do fornecedor de R$ 3.760,24 e o custo de aquisição de R$ 4.305,78.

As filas de revisão em lote do Bling filtram notas pelo proprietário da conexão e conferem a empresa ao aplicar uma seleção assinada. O transporte e os agendamentos da segunda conexão ainda exigem adaptação.

A conferência individual das notas de venda e compra consulta o proprietário da conexão também no acesso direto por URL. As filas filtram o histórico das consultas e as séries pelo mesmo proprietário. A revisão individual de vendas verifica a empresa ao preparar a nota, vincular produtos, aprovar, ignorar ou reabrir. A segunda conexão permanece pendente.

Cada agendamento de busca de notas pertence a uma empresa, com cursor e periodicidade próprios para vendas e compras. A migration atribui os agendamentos históricos à Mercadovet. O processo atual atende somente a conexão Mercadovet e revalida o acesso empresarial do responsável antes de cada página no laboratório multiempresa.

### Conexões Bling por empresa

O administrador acessa Conexão Bling no contexto de cada empresa. Cada conexão guarda seu emitente, tokens cifrados e datas de expiração e consulta. O retorno OAuth só aceita a empresa em que a autorização começou. A consulta e a renovação selecionam a credencial pela empresa. A desconexão afeta somente os tokens da empresa selecionada.

A Mercadovet preserva o cadastro histórico de ID 1. A Agro usa o CNPJ de seu cadastro ativo, os parâmetros BLING_AGRO_CLIENT_ID e BLING_AGRO_CLIENT_SECRET e o mesmo endereço de retorno cadastrado para os aplicativos. O laboratório bloqueia o transporte e ignora credenciais externas. A validação compara tokens sintéticos das duas empresas. As filas operacionais, a conciliação bancária e o processamento automático da Agro ainda dependem da adaptação dos respectivos serviços.

### Consulta de notas e agendamento da Agro

As filas de vendas e compras da Agro recebem as notas da conexão selecionada. A busca manual e o processamento em segundo plano usam a empresa da consulta tanto na listagem quanto na leitura de cada documento. A agenda verifica o acesso do responsável a cada página. A conferência nessa etapa é de consulta; a confirmação comercial de vendas e compras da Agro possui regras próprias. As filas, chaves e cursores foram exercitados com transporte simulado.

Os formulários de conexão, agenda e consulta de notas identificam a empresa da tela. No modo multiempresa, o servidor recusa envios com empresa ausente, duplicada ou diferente da sessão antes de executar o pedido.

### Compensação de parceiros

No laboratório 3.0 o módulo de vendas e o livro de comissões operam com a empresa 1. O vínculo valida a titularidade no PostgreSQL e no serviço. A Agro e o consolidado continuam fora da operação de comissões até a habilitação dos respectivos documentos de venda.

A migração compartilhada 0006_titlelink preserva vínculos preexistentes do 2.0. A migração 0008 concilia os ramos e protege o CNPJ. A suíte commissions.test_compensation cobre a apuração, os títulos, o estorno e a recusa dos contextos Agro e grupo.

### Conferência de notas da Agro

Compras e vendas têm consulta individual, filtro por número e atualização por ID na conexão Agro. A divergência de compradora oculta itens, parcelas e contraparte. A fila de vendas inclui erros por padrão. A compra normal para estoque admite rascunho vinculado à nota se o XML identifica a Agro e o fornecedor é externo. A suíte integrations.test_agro_review cobre reenvio, divergência posterior, conciliação, unidade, troca de empresa e bloqueio de confirmação. O rascunho permite edição gerencial. Permanece pendente o lançamento de vendas.

## Comissões em 15/12/2026

Apuração líquida, filtros, detalhamento dos ajustes e exportações equivalentes à revisão do 2.0. Conferência histórica restrita à empresa principal. O grupo e a Agro não podem executar a ação nesta fase.

Comissões sobre lucro em 15/12/2026 — Mesmo padrão automático nas vendas habilitadas, com canais da empresa principal e conferência dos valores fixos.

26/12/2026 — Conferência horária de saldos e atualização em lote do PR #151. A fila respeita o CNPJ da conta e da conexão. O comando em tela é restrito à empresa ativa, com proteção contra troca de sessão. O bloqueio de rede do laboratório permanece.

### Fluxo de caixa da Agro — ADR 0139

Exportação diária por conta ou conjunto de contas em PDF e Excel. Ensaio local com venda de R$ 100 e recebimento de R$ 20, filtro inválido e troca de empresa. Não atesta equivalência de todos os relatórios.

### PRs de desenvolvimento
#228 — referência da matriz, dois testes do #209 e ensaio histórico. #229 — captura lógica isolada. #230 — fluxo diário da Agro. O ensaio adicional de reinício local processou 1.002 eventos sintéticos sem duplicação.

#231 — reinício confirmado em contêiner descartável. ADR 0140 — painel do destino com quatro testes locais. Sem habilitação do consumidor de produção.

### ADR 0141 — Regras tributárias
Contrato da tabela sales_taxrule da main auditada validado com origem sintética e destino Django. Cinco testes locais aprovados, incluindo os quatro do painel. A gravação em tabela do ERP foi validada somente em laboratório.

#233 — Regras tributárias em laboratório. Extensão da ADR 0141 verifica reversão e perda de confirmação após commit. O serviço contínuo permanece desativado.

#234 — Confirmação após commit no laboratório tributário. A conferência adicional da ADR 0141 testa divergência com totais iguais e repetição segura do lote. Sem autorização de corte.

### ADR 0142 — Canais e comissionados
Após #235, o laboratório cobre os vínculos entre canais e comissionados da Mercadovet e a reversão conjunta com regras tributárias. Comissionados com usuário associado permanecem bloqueados até validação de identidade.

### ADR 0143 — Identidades de comissionados
Após #236, a associação explícita em laboratório permite traduzir identificadores com verificação de permissão por empresa. Testados colisão com usuário da Agro, revogação, desvinculação e bloqueio de reutilização. Homologação operacional pendente.

### ADR 0144 — Catálogo compartilhado
Após #237, o laboratório inclui marcas, categorias, produtos e composição de kits. A transformação preserva a política independente da Agro. Conferência do estoque por local e empresa continua pendente.

### ADR 0145 — Estoque por titular
Após #238, os saldos importados da Mercadovet são conferidos separadamente do agregado com a Agro. Pendentes livro de movimentos, estornos e CMV.

### ADR 0146 — Histórico de estoque
Após #239, o ensaio inclui operações e movimentos imutáveis, saldos por depósito, estorno vinculado e comparação com CMV de venda sintética. A certificação da DRE e a migração integral permanecem pendentes.

Complemento da ADR 0146 após #240 — validação de CMV por item e consumo original sem reaplicar vendas.

### ADR 0147 — Vendas
Após #241, o laboratório cobre snapshot e eventos das três tabelas de venda, itens e consumos. O teste verifica CMV, contribuição, vínculos e ausência de criação autônoma de títulos. Homologação dos demais efeitos contábeis e financeiros pendente.

Complemento do #242 — captura de taxas extras e conferência exata do total da venda, incluindo rejeição de um centavo de divergência.

### ADR 0148 — Revisões após #243
Captura das correções de valores, alíquotas e custos da venda, com validação transacional no destino. Homologação financeira e contábil ainda pendente.

### ADR 0149 — Financeiro após #244
Contas, títulos, operações e lançamentos em laboratório. Validação de contrapartidas antes da confirmação. Permanecem bloqueadas parcelas de compras ainda sem contrato.

### ADR 0150 — Compras e contas a pagar após #245
Referência do 2.0 em 1f5bdaa, incluindo #97 e #150. O ensaio PurchaseStream aceita parcelas das compras de estoque importadas e preserva as condições originais após edição financeira auditada. Confere estoque, baixa parcial, estorno, cancelamento e rejeição atômica de divergência. Escopo sintético e parcial. Itens sem estoque e obrigações fiscais externas seguem pendentes.

### ADR 0151 — Consumo e obrigações fiscais após #246
Origem #97 e #150 na referência 1f5bdaa. O cenário sintético ConsumptionStream confere classificação de consumo, competência, correção auditada de despesa direta, títulos separados e DRE individual sem reflexo na Agro. A homologação de toda a DRE e a correspondência dos cadastros preexistentes seguem pendentes.

### ADR 0152 — Reagendamentos após #247
Referência 1f5bdaa. O ensaio PurchaseStream separa o vencimento vigente do contratual e preserva a programação em tabela isolada. A operação do 3.0 permanece sem acesso a essas programações. A ativação operacional na virada continua pendente.

### ADR 0153 — Livro de comissões após #248
Origem 1f5bdaa. CommissionStream confere crédito, débito, compensação posterior, estorno, pagamento vinculado e emissão de seis arquivos sintéticos. A conferência integral com o histórico permanece pendente.

### ADR 0154 — Auditoria após #249
Origem 1f5bdaa. AuditStream preserva os eventos da origem e os registros locais em colisões de ID. O teste valida bloqueio e retomada com autor mapeado e rejeita exclusões de histórico. Homologação integral pendente.

### ADR 0155 — Monitoramento após #250
Recurso do 3.0 para a transição. DurableTaxFeed confere contagem de eventos, atraso por confirmação da origem e drenagem. Sem alteração no 2.0. A verificação global continua independente.

### ADR 0156 — Leitura periódica após #251
Recurso exclusivo do laboratório 3.0. DurableTaxFeed verificou drenagem automática, falha de conexão, reprocessamento e confirmação perdida sem duplicar atualizações. Sem alteração na origem 1f5bdaa. Ensaio contínuo integrado pendente.

### ADR 0157 — Publicação integrada após #252
Referência 1f5bdaa. IntegratedStream testa a retomada dos contratos disponíveis com 600 eventos de auditoria e efeitos financeiros e de estoque na mesma transação. Validação sintética, sem acesso operacional.

### ADR 0158 — Reinício após #253
Referência 1f5bdaa. Ensaio integrado com 3.000 eventos de auditoria, medição de retenção e verificação do avanço do slot. Sem autorização de produção ou certificação de capacidade.

### ADR 0159 — Recuperação após #254
Referência 1f5bdaa. IntegratedStream validou rollback e reentrega com o leitor interrompido, além da drenagem de 21 transações de 250 eventos. Dimensionamento em servidores independentes pendente.

### ADR 0160 — CRM após #255
Origem 1f5bdaa. CRMStream verifica histórico e titularidade da Mercadovet. Regras, limites e lotes permanecem isolados. A cobertura do ensaio não libera o CRM da Agro.

## CRM — ADR 0161

Prazos e cotas independentes por empresa. Preservados os identificadores legados e o bloqueio de contato. Testes em apps.crm.test_preferences e apps.crm.test_settings_company. A operação da carteira da Agro permanece pendente.

## CRM — ADR 0162

A Mercadovet preserva a carteira e a herança opcional. O modo multiempresa exige vínculo ativo para funcionários. Cobertura em apps.crm.test_wallet_access para revogação, concessão explícita, elegibilidade da Agro e histórico.

## CRM por empresa — ADR 0163

Referência da main consultada em 28/12/2026 `1f5bdaacc3941f3f66323458bb2a3999cedca4dd`. A migração 0008 preserva o histórico e separa carteiras por titular. Ver apps.crm.test_company_operations para os fluxos por empresa. A consulta deste módulo não altera o marco da auditoria geral.

## Planejamento de compras — ADR 0164

Referência da main consultada em 28/12/2026 `1f5bdaacc3941f3f66323458bb2a3999cedca4dd`. A Agro reutiliza o cálculo de reposição e separa filtros, saldo, mínimo comercial, fornecedores e exportações. Testes em apps.inventory.test_agro_planning e apps.integrations.test_agro_review. O marco da auditoria geral permanece inalterado.

## Estoque e preços — ADR 0165

Referência consultada em 28/12/2026 `1f5bdaacc3941f3f66323458bb2a3999cedca4dd`. Conciliação XLSX/JSON, histórico, contagens, preços e comparação Bling adaptados por titular. Testes sintéticos em apps.integrations.test_agro_stock, apps.integrations.test_stock_comparison e apps.inventory. Sem alteração do marco de auditoria geral.

### 28/12/2026 — Cobertura do histórico de inventário

Origem 2.0 em 1f5bdaacc3941f3f66323458bb2a3999cedca4dd. ADR 0166. InventoryHistoryStream passou em PostgreSQL sintético e os dois testes de classificação e ordem de colunas passaram. Dos 79 modelos tabulares da aplicação, 54 têm contrato no laboratório, incluindo quatro arquivados. A verificação da referência e das colunas complementa a revisão funcional dos PRs.

### 28/12/2026 — Pagamento no vencimento da Agro

Referência da main em 1f5bdaacc3941f3f66323458bb2a3999cedca4dd, apps/finance/due_payments.py. ADR 0167. Liquidação do saldo na data do vencimento com conta e contexto da Agro. Passaram 21 testes locais de despesas da Agro e pagamento no vencimento. Sem reativar a fila legada no laboratório.

O PR #262 integrou a cobertura de inventário (ADR 0166) em 8ff031c837154e6a208eced7953ec9beac43f2cd. Regressão de 1.209 testes, dos quais 71 executados separadamente, e três origens históricas aprovadas.

### 28/12/2026 — Central de notificações

Referência da main em 1f5bdaacc3941f3f66323458bb2a3999cedca4dd. ADR 0168. Estoque mínimo, margem e vencimentos com titulares independentes, permissões, leituras e preferências por empresa. Em PostgreSQL de laboratório, 31 testes aprovados e um teste de navegador separado. A configuração geral permanece única. A migração histórica das notificações por CDC continua pendente.

PR #263 integrado em 9aa2d3c063fa13889d403b5a6da4ce2a52fa79b0. A regressão do pagamento no vencimento foi aprovada antes da integração.

### 28/12/2026 — Títulos manuais da Agro

Main 1f5bdaacc3941f3f66323458bb2a3999cedca4dd. Serviços de títulos manuais, classificações e edição do Financeiro adaptados para o segundo CNPJ. ADR 0169. Integração com o PR #264 para alertas dos títulos a receber. Regressão local em PostgreSQL com 129 aprovados e oito testes de navegador separados. Seis cenários específicos passaram, incluindo o encaminhamento de alertas. Não habilita migração real.

### 29/12/2026 — Transferências e retiradas da Agro

Main conferida em 1f5bdaacc3941f3f66323458bb2a3999cedca4dd. Os serviços de transferência e o relatório de retiradas do Financeiro foram adaptados para a Agro sobre o PR #265. ADR 0170. Conferidas previsão, confirmação, reenvio, cancelamento, estorno, extrato, retirada líquida e isolamento de contas. PostgreSQL sintético com 117 testes aprovados e sete de navegador separados. A revisão não libera operação bancária externa ou migração de produção.

### 29/12/2026 — Arquivo de notificações e conferências bancárias

Referência 1f5bdaacc3941f3f66323458bb2a3999cedca4dd. Incremento sobre o PR #266, ADR 0171. Cinco contratos de notificações e quatro de conferência bancária publicada. O ensaio preserva a origem dos dados sem autorizar rotinas ou movimentar o Financeiro. A regressão local de transição, paridade e captura passou nos 28 testes após correção da limpeza do laboratório. Total de 63 contratos, sendo 13 em arquivo isolado, e 16 tabelas pendentes. Cobertura de esquema não implica homologação operacional.

### 29/12/2026 — Documentos fiscais e recuperação de vendas

Origem 1f5bdaacc3941f3f66323458bb2a3999cedca4dd, sobre o PR #267. O laboratório preserva sete históricos de importação em arquivo isolado e aplica a recuperação de vendas com conferência de custo e autoria. ADR 0172. Foram aprovados 32 testes locais de captura, transição e paridade. Total previsto de 71 contratos, 20 em arquivo e oito tabelas pendentes. A integração externa continua bloqueada.

### 29/12/2026 — Configurações e validação da publicação

Origem 1f5bdaacc3941f3f66323458bb2a3999cedca4dd, sobre o PR #268. ADR 0173.
O ensaio cobre 76 das 79 tabelas inventariadas, com 51 destinos diretos e 25 arquivos
isolados. A conexão, a preparação da consulta bancária e o cache Bling continuam
excluídos. Passaram os 33 testes de captura, transição e paridade em base nova e
reutilizada, com 5.250 eventos no teste de fluxo de cada execução. Dados sintéticos.

### 29/12/2026 — Escoamento de eventos

Referência 1f5bdaacc3941f3f66323458bb2a3999cedca4dd, sobre o PR #269. ADR 0174.
A fila pendente adia a leitura integral de comparação. Passaram os 33 testes locais,
incluindo uma gravação concorrente durante a conferência e o ensaio de 5.250 eventos.
Mantidos os 76 contratos de laboratório e as três exclusões do Bling.

### 29/12/2026 — Tratamento das três tabelas Bling

Origem 1f5bdaacc3941f3f66323458bb2a3999cedca4dd, após os PRs #268, #269 e #270.
ADR 0175. Classificação das 79 tabelas em 51 destinos diretos, 25 arquivos e
três tratamentos restritos à cópia, sem pendências de classificação. Permanecem
76 contratos de captura. O ensaio PostgreSQL local confirmou recusa de fila ativa,
limpeza idempotente, preservação da identidade e bloqueio do esquema multiempresa.
A regressão histórica confere as três exceções antes e depois das migrations.
A homologação operacional e o acesso aos arquivos continuam pendentes.

### 29/12/2026 — Etapa 1, inventário funcional

Base 3.0 c47a49cc201f9c86ca9dbded701ae2355bb38bd5 e origem 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.
Ver [matriz de rotas](MVET_3_0_ROTAS.csv) e [critérios](adr/0176-inventario-funcional.md).
Há 165 entradas na origem e 243 no destino. Na Agro, 45 passam pelo controle
de contexto, 62 têm caminho alternativo a comparar, 57 não têm alternativa
mapeada e uma é a administração global. A matriz técnica inicial tem mais
4.014 itens para inspeção. Nenhuma contagem comprova equivalência econômica.

O Dashboard, a API, a ordem dos cartões e a evolução são restritos pela seleção
de empresa. Em apps/reporting/views.py há consultas de compras, estoque e
vencidos da titular 1 e preferência somente por usuário. Corrigir na etapa 2.
A baixa no vencimento da Agro está em agro_payment, a atualização de compras
Bling em bling_agro_review e a confirmação e o cancelamento de vendas manuais
em agro_manual_detail. Validar as diferenças antes de criar operações novas.

### 29/12/2026 — Etapa 2, Dashboard individual (ADR 0177)

Sobre o inventário do PR #272. Dashboard, API, evolução, preferências e exportação
PDF e Excel por canal segregados por empresa. Testes locais em PostgreSQL com
saldos diferentes, prejuízo, canais cruzados, aba antiga e revogação. A rota
genérica de exportação continua restrita na Agro aos indicadores. A consulta
de compras da Agro e o painel consolidado requerem entregas próprias.

### 29/12/2026 — Etapa 2, Grupo MVet (ADR 0178)

Sobre o PR #273, a tela e a API do Grupo compartilham os cálculos da DRE e
exigem acesso às duas empresas. No PostgreSQL sintético, 21 testes passaram,
incluindo pendência fiscal, eliminação de receita, imposto externo, estorno,
saldo por titular, falta de permissão e bloqueio de POST. O consolidado
comercial por canal e a evolução do Grupo permanecem em revisão.

### 29/12/2026 — Fechamento das pendências de Dashboard (ADR 0179)

Sobre o PR #274 e a main 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.
Evolução mensal, período comparativo, canal por titular, ordem local e detalhes
de compras e obrigações. Dez testes locais em PostgreSQL passaram com dados
sintéticos. A aceitação da ordem no navegador depende do teste Chromium no CI.

### 29/12/2026 — Etapa 3, consulta de vendas (#276, ADR 0180)

A Agro compartilha as rotas de listagem, detalhe e resultado com seleção pelo
contexto empresarial. Pesquisa por documento, cliente, SKU e produto, filtros
por origem, período, situação, canal e depósito. Testes de acesso direto,
permissões e preservação de estoque e títulos com dados sintéticos.
A recuperação e as correções comerciais permanecem em revisão.

### 29/12/2026 — Recuperação de vendas da Agro (#277, ADR 0181)

Em Vendas → Todas as vendas → venda cancelada → Recuperar venda, o administrador
pode desfazer um cancelamento indevido com estorno íntegro. Só a taxa pode ser
corrigida. Mantém competência, CMV e vínculo fiscal e recalcula a comissão de
lucro. Bloqueia histórico financeiro e vínculos incompatíveis. Migração sales 0036.

### 29/12/2026 — Etapa 3, vendas (#276 a #278)

Referência auditada da main em 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.
Testes de laboratório sintéticos. O inventário de rotas identifica os caminhos
alternativos como parciais por padrão. A matriz revisada incorpora as evidências
por operação de docs/parity_evidence.csv. O Grupo permanece gerencial.

| Operação | Comportamento da Agro | Evidência |
|---|---|---|
| Listagem, pesquisa, detalhe e API | Duas origens e permissões independentes | #276, test_agro_bling_register |
| Rascunho, edição, confirmação e cancelamento | Rotas dedicadas e controle de revisão | test_lifecycle, test_no_cost_and_stale_edit, test_agro_sale_confirm_repeat_and_cancel |
| Recuperação | Mesma competência e saída histórica vinculada | #277, test_agro_recovery_commission_and_replay |
| Valores e imposto | Receita, custos, margem, DRE, relatório e API | #278, test_agro_commercial_result |
| Canal e depósito | Estorno e saída atômicos, componentes e CMV preservados | #278, test_agro_correction_relocate_recover_return |
| CMV do Bling | Prévia assinada, sem reimportar NF ou lançar estoque | #278, test_agro_bling_commercial_cost |
| Recebível e comissão | Preservação de título e recebimentos, recálculo pela regra original | #278, test_agro_correction_with_receivable |
| Devolução, reembolso e estornos | Crédito limitado e reversão em ordem | #278, test_agro_corrected_refund_cycle |
| Regularização interempresas | Correção bloqueada enquanto houver cobertura ativa | #278, test_coverage_full_repeat_cancel_and_reversal |

A administração dos contratos de comissão pertence à etapa 4. A validação
operacional com dados reais permanece condicionada à autorização específica.

Resultado local do #278 em PostgreSQL isolado — 187 testes aprovados, verificação
do Django sem problemas, sem migrações pendentes de geração. Matriz regenerada
e conferida com --check. Regressão integral registrada nos checks do PR.

### 29/12/2026 — Etapa 4, cadastro e condições da venda (#279, ADR 0183)

Referência da main em 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.
A Agro mantém seu livro e sua apuração. O cadastro tem percentual próprio,
padrão independente e vínculo por usuário. A venda manual e o Bling aceitam
seleção direta e valor fixo. Regras e taxas já aplicadas ficam congeladas.
Um canal antigo conserva sua regra até o gestor optar pelo uso do cadastro.

| Operação | Evidência de laboratório |
|---|---|
| Escolha na venda e parcelas | test_agro_payee_selection_and_schedule |
| Bling e alteração entre preparação e confirmação | test_agro_bling_explicit_fixed |
| Zero individual, automático sem lucro e fixo em zero | test_agro_individual_zero_overrides_general, test_agro_fixed_zero_removed_in_draft_and_no_profit, test_agro_fixed_zero_and_employee_scope |
| Sem comissionado e sem obrigação de pagamento | test_agro_unassigned_fixed_is_cost_only |
| Imposto após pagamento, PDF e Excel | test_agro_fixed_partial_and_statement |
| Acesso e revogação por empresa | test_agro_employee_company_required, test_agro_fixed_zero_and_employee_scope |

Rodada local em PostgreSQL isolado com 265 testes aprovados. Três testes
adicionais executados após ajustar a memória de auditoria e a validação de
acesso passaram. A regressão geral e o teste em navegador constam do PR.
A equivalência dos ajustes de contratos já confirmados, da conferência
histórica e da integração com títulos de comissão permanece em revisão.

### 29/12/2026 — Etapa 4, revisão de planos confirmados (#280)

Origem na main auditada acima, em apps/commissions/services.py (adjust e
revise_schedule), review.py (check_history) e nas ADRs 0053 e 0059.
Base do 3.0 no PR #279, commit dacaf44dc5f7085858b54aff54db567721faf881.
A ADR 0184 detalha a adaptação às baixas do Financeiro da Agro.

| Comportamento na Agro | Evidência |
|---|---|
| Recalcular após pagamento e absorver diferença por parceiro | test_agro_plan_adjust_paid |
| Conservar parcelas recebidas, reservas futuras, posição e previsão por corte | test_agro_plan_schedule_guards, test_agro_plan_schedule_cutoff |
| Fixar zero, voltar ao automático, revisar imposto e estornar devolução | test_agro_plan_fixed_tax_return_and_revert, test_agro_bling_explicit_fixed |
| Conferir planos sobre lucro em lote, identificar diferenças sem lançar | test_agro_plan_history_check |
| Isolar permissões e reverter falha de auditoria | test_agro_plan_permissions_rollback_cancel |
| CMV efetivo e exportação dos três modelos em PDF e Excel | test_agro_plan_revision_exports_and_cmv |
| Percentual sobre produtos e mudança de prazo | test_agro_plan_products_schedule_does_not_change_rate_or_receipts |

A matriz detalhada mantém commission_action parcial até a validação integral
das ações financeiras. Permanecem a equivalência do título de comissão e das
compensações, a comparação completa dos três demonstrativos e a homologação
posterior com base autorizada. A entrega não ativa integrações operacionais.

Regressão local aprovada em PostgreSQL isolado com 275 testes, verificação
do Django, conferência de migrations e matriz de rotas reproduzível.
A regressão geral e a navegação em Chromium são verificadas no PR.

### 29/12/2026 — Etapa 4, títulos consolidados e compensação (#281)

Referência na main auditada em apps/commissions/obligations.py e
CompensationTests.test_linked_title_payment_revision_and_reversal.
A ADR 0185 documenta o vínculo segregado da Agro com o Financeiro.

| Cobertura | Evidência de ManualAgroTests |
|---|---|
| Baixa parcial, repetição, imposto retroativo, quitação, DRE e estorno único | test_agro_linked_title_payment_revision_and_reversal |
| Titularidade, permissões, versão, juros, baixa futura e cancelamento | test_agro_linked_title_guards |
| Estorno de recebimento sem criar novo débito | test_agro_linked_title_receipt_reversal |
| Nova liberação, devolução e recuperação do valor | test_agro_linked_title_partial_return_undo |
| Compensação parcial e integral de saldo anterior | test_agro_linked_title_carry_and_offset |
| Baixa futura efetivada por passagem da data e atualização explícita | test_agro_linked_title_future_refresh |
| Bloqueio entre CNPJs e referências financeiras exclusivas do modelo de auditoria | test_agro_linked_audit_and_company |

Regressão local com 333 testes aprovados no PostgreSQL isolado. Após
acrescentar o detalhamento financeiro, os sete casos de vínculo passaram.
A comparação visual e numérica completa dos três demonstrativos em múltiplas
competências continua pendente. Migração real e implantação não autorizadas.

Reexecução da seleção ampliada com o caso adicional de auditoria e
segregação incluído no conjunto final. Todos os 334 testes passaram.

### Etapa 4 — Demonstrativos por competência (#282, ADR 0186)

Referência main `1f5bdaacc3941f3f66323458bb2a3999cedca4dd`. Base 3.0
`6d7b8263fdc59efdad5b6ff2b95243f0d3cfb25f`. A Mercadovet mantém seu livro.
A Agro compartilha os indicadores comerciais e a apresentação das previsões.
A visão Grupo permanece gerencial.

| Evidência em ManualAgroTests | Verificação |
|---|---|
| test_agro_statement_commercial_parts | Parcelas, valores únicos por venda, restrições e primeira página |
| test_agro_statement_credit_next_month | Transporte de saldo e compensação nos três modelos |
| test_agro_statement_historical_cost_tax_and_reversal | Preservação do corte após revisões e estorno |

Ensaio sintético de exportação com inspeção visual dos três PDFs e validação
do XML dos três XLSX. O pagamento da Agro é por parceiro. A composição de
uma revisão dentro do mês pode diferir por usar a taxa no corte. A conferência
do líquido separa recebimentos, pagamentos e saldo anterior com demais ajustes.
A homologação com histórico real continua pendente de autorização.

Regressão local em PostgreSQL isolado com 337 testes aprovados. Verificações
do Django e da matriz concluídas sem erros. Sem migrations novas.

### Etapa 5 — Fornecedores (#283, ADR 0187)

Comparação com as cinco rotas de fornecedores da main
`1f5bdaacc3941f3f66323458bb2a3999cedca4dd`. A Agro tem rotas específicas
para o diretório, o detalhe, a criação, a edição e a API de resumo. O
cadastro é compartilhado, com edição restrita e sem observações privadas.
O histórico e as parcelas são exclusivos da titular. Grupo bloqueado.

AgroReviewTests.test_agro_supplier_history confere duas empresas com o mesmo
fornecedor, recebimento, duas parcelas, baixa parcial e isolamento da API.
AgroReviewTests.test_agro_supplier_permissions cobre o perfil de compras,
o perfil de relatórios, o gestor, a troca de contexto e a revogação.
Planejamento, cotações e compras manuais permanecem no backlog da etapa.

Regressão local da etapa com 230 testes aprovados em PostgreSQL isolado.
Verificações do Django e da matriz sem erros e sem novas migrations.

### Etapa 5 — Compras manuais da Agro (#284, ADR 0188)

Referência 2.0 `1f5bdaacc3941f3f66323458bb2a3999cedca4dd`. Base do 3.0
`7a8fb801613f2b20df1678eff9693841c00caa91`. Mantidos os serviços de
rateio e o livro financeiro. Origem manual independente do Bling.
A lista permite pesquisar ambas as origens e exportar por titular.
O Grupo não efetua compras. A matriz mapeia as transições para a ação
protegida da Agro.

ManualPurchaseTests cobre reenvio, edição incompleta, data inválida com
rollback, recebimento direto e separado, baixa parcial, reversão, estoque,
consumo, bonificação, segregação, precisão, filtros, PDF e Excel. A emissão de
obrigações fiscais externas e a homologação com dados reais seguem pendentes.

PostgreSQL isolado com 263 testes aprovados na seleção ampliada, incluindo
os nove casos de ManualPurchaseTests. Matriz e verificações Django aprovadas.

### Etapa 5 — Tributos externos (#285, ADR 0189)

Complemento do #284 para a rota purchase_tax_obligation. Referência
`1f5bdaacc3941f3f66323458bb2a3999cedca4dd` da main.
A Agro reutiliza a obrigação por compra e tributo com autorização local,
controle de revisão e validação PostgreSQL. Testes sintéticos com ST e
DIFAL separados do título do fornecedor, incluindo rejeição de conta
estranha e título sem origem. Sem acesso à base real.

Regressão local de 265 testes aprovada no PostgreSQL isolado, incluindo
os dois casos fiscais. Matriz e verificações Django aprovadas.

### 30/12/2026 — Etapa 5, compras e fornecedores

Referência main 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.
Base develop/mvet-3.0 5927ffb4fa64b5dd8c8380359eb2d87fb4cee4c5.
Fornecedores (#283), compras externas (#284), obrigações fiscais (#285)
e complementos (#286, ADR 0190). O rateio da Mercadovet é reutilizado na
Agro com validação por NCM e por item. As notas comerciais, os vínculos
de planejamento e as obrigações permanecem segregados por empresa.

Regressão local de 300 testes aprovada em PostgreSQL isolado, incluindo
reclassificação de consumo na DRE, edição de rascunho Bling sintético,
rateio, cancelamento, cotação e permissões. Verificações Django e matriz
de rotas aprovadas. Evidências por ação em docs/parity_evidence.csv.
A homologação com dados reais e a implantação continuam pendentes.

O primeiro ensaio de atualização do laboratório anterior apontou diferença
em auth.permission pela geração automática de permissões da nota. A 0028
desativa essa geração. O comparador histórico permanece inalterado.

### 30/12/2026 — Etapa 6, estoque e catálogo (#287, ADR 0191)

Referência main 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.
Base develop/mvet-3.0 7136d38805fe0c18b0b434727f335e20829a2ae1.
Comparadas as rotinas de estoque e produtos do 2.0 com o livro por
titular do 3.0. As operações manuais, o catálogo e a API de busca usam
o contexto validado. A lista da Agro e os arquivos de estoque compartilham
filtros e posição por depósito. A rota genérica de exportações segue
parcial até a revisão dos demais relatórios.

Em PostgreSQL isolado, a regressão ampliada identificou 401 testes,
396 aprovados e cinco casos de navegador reservados à CI. Na revisão final
64 testes específicos aprovados, incluindo lotes, repetição, histórico
de kits, permissões, filtros, PDF, Excel e eliminações. As contagens se
sobrepõem. Sem alterações de esquema ou do histórico de produção.

O ensaio com interempresa conferiu a posição física e a eliminação da
diferença interna depois da remessa e do estorno. Mantidas as evidências
de cobertura integral e parcial, competência e imposto em AgroReviewTests,
de títulos da compradora em AgroInvoiceTests e de devoluções em
IntercompanyTests. A simulação de preço não substitui o XML homologado.
O arquivo parity_evidence.csv detalha a revisão por ação. As 13 rotas
adicionadas ao contexto duplo exigem homologação operacional. A matriz
automática do sistema inteiro ainda sinaliza 18 rotas ausentes na Agro,
fora deste conjunto. Nenhuma liberação para dados reais ou implantação.

## Etapa 7 — Financeiro em 30/12/2026

PR #288, ADR 0192, base 3.0 e7856fe. Referência 2.0 inalterada desde a
auditoria de 29/12. Comparação dos serviços, filtros, formulários, telas e
testes financeiros com o checkout da main indicada no início deste documento.
A migration 0025 altera apenas o esquema 3.0 e mantém os lançamentos.

| Operação | Referência 2.0 | Agro 3.0 | Evidência sintética |
|---|---|---|---|
| Contas e extratos | financial_account, financial_account_delete, financial_account_entry | Conta sem uso, lançamento idempotente, saldo sem efeito do filtro e estorno | AgroParity, ConcurrentAgroEntries |
| Caixa e API | finance, financial_day, cash_api | Realizado por padrão, projeção por titular e detalhe diário | AgroParity.test_schedule_partial_forecast_and_api |
| Documentos comerciais | financial_cancel, financial_schedule | Cancelamento individual e reagendamento com revisão | ManualPurchaseTests.test_cancel_single_agro_term |
| Baixas, vencimento e lotes | financial_settle, financial_due_payment | Juros, multa, desconto, estorno e saldo pendente | AgroTitles, AgroExpenseTests e ManualAgroTests |
| Renegociação e devoluções | finance, financial_titles | Próxima parcela efetiva e dedução de devoluções | ManualAgroTests.test_reschedule_single_moves_cash_into_period e test_agro_daily_forecast_after_partial_return |
| Classificações e arquivos | financial_title_reclassify, report_export | Histórico, PDF e Excel com titular e permissão | AgroParity.test_classification_history_and_files |
| Transferências e retiradas | financial_transfer, financial_withdrawals | Previsão, confirmação, estorno e retirada líquida | AgroBank |
| Grupo | finance | Consulta de disponibilidades por empresa e total, sem escrita | AgroExpenseTests.test_group_cash_requires_both_grants_and_shows_only_posted_ledger |

O arquivo parity_evidence.csv relaciona cada uma das 24 rotas financeiras
à evidência por titular e registra o Grupo separadamente. A matriz automática
só identifica rotas. Cinco lacunas de mapeamento resolvidas. Ainda indica 13
ausências em outros módulos e exige revisão de equivalência das rotas parciais.

Em laboratório com PostgreSQL isolado, passaram 265 testes integrados,
incluindo concorrência e restrições diferidas. Check do Django sem problemas e
nenhuma migration pendente de geração. Regressão geral, histórico, CDC e
navegadores são verificados no PR. Homologação operacional depende de cópia
isolada autorizada. Nenhum acesso ao banco real ou agendamento externo.

### Etapa 8 — Integrações Bling · 30/12/2026

PR #289, ADR 0193. Referência 2.0 inalterada em 1f5bdaac. Mantidos os
fluxos bancários de #151, #224 e #226 indicados na revisão acima.

| Fluxo | Adaptação e evidência |
| --- | --- |
| Conexão | AdapterTests cobre retorno após troca de empresa, renovação com credencial própria, emitente divergente e desconexão. |
| Agendas e consultas | ScheduleTests e AdapterTests verificam cursor, repetição de IDs externos e isolamento da consulta. |
| Lote | BulkTests e AgroReviewTests verificam seleção, assinatura da prévia, revisão, permissões e ausência de efeitos financeiros ou de estoque. |
| Conferência | AgroReviewTests cobre canais, depósito, frete, SKU, NCM, classificação, preparação, rejeição, reabertura e confirmação individual. |
| Bancos | BankTests cobre as duas filas, recuperação de lacunas, limites, volume, histórico e painel gerencial do Grupo. |

A matriz revisada relaciona as 23 rotas Bling de origem a testes da Agro,
incluindo o estoque do #287. O inventário automático indica 12 ausências
em outros módulos. Após aplicar as evidências, restam 11 ausências e 29
rotas parciais no conjunto de 165 rotas de origem. As classificações de
implementação não substituem homologação operacional.

PostgreSQL isolado, 305 testes de integrações aprovados e 14 de navegador
reservados à execução com Chromium. Após os ajustes de datas de consulta
e seleção expirada, 152 testes direcionados aprovados. Verificações Django
e de geração de migrations sem pendências. A regressão geral e os ensaios
de navegador, migração histórica e CDC ficam registrados no PR. O laboratório
não utiliza o Bling real nem o banco operacional.

## Etapa 9 — DRE e relatórios em 31/12/2026

O PR #289 foi integrado em bc30f5c1b6978a7117995466fd1c814622714039.
As quatro verificações passaram, com 1.331 testes distintos, incluindo
75 executados na etapa de navegador. A main permaneceu em
1f5bdaacc3941f3f66323458bb2a3999cedca4dd. O PR #290 dá continuidade à
base do Bling e não copia migrations do 2.0. Ver ADR 0194.

A DRE da Agro passou a usar comparação mensal, acumulado e filtros da DRE
individual. As aberturas verificam empresa, datas, linha e canal. Os testes
FinancialSources.test_income_interest_and_reversal_are_scoped e
ManualAgroTests.test_agro_dre_company_sources_months_and_channel conferem
a soma e a autorização. ManualAgroTests.test_agro_dre_exports_and_privileges
cobre a exportação individual. A conferência do Grupo inclui regularização
parcial, devolução, custo de origem, eliminação da receita interna e manutenção
do tributo externo em IntercompanyTests.test_tax_elimination_and_undo,
test_partial_return_restores_original_spread e
AgroReviewTests.test_dre_coverage_competence_and_group.

### Inventário da referência do 2.0 e cobertura na Agro

A tabela reúne o que já existia e as adaptações deste PR. Uma evidência de
operação não substitui a conferência visual e financeira com a mesma base
histórica. Os novos arquivos reproduzem as modalidades PDF e Excel da
referência. Caixa e títulos conservam rotas próprias da Agro.

| Área | Correspondência no 3.0 | Teste de referência |
|---|---|---|
| Vendas | Consulta por cliente e SKU, totais e filtros | AgroReviewTests.test_agro_report_isolated_totals_filters_and_exports |
| Canal | Planilha, cartões e arquivos por titular, com acesso a custos e margens | ManualAgroTests.test_agro_sales_sheet_channels_cost_access_and_files |
| Compras | Consulta e exportação filtradas | ManualPurchaseTests.test_filtered_exports |
| Compras a pagar | Vencimento vigente, fornecedor, mês e parcela | ManualPurchaseTests.test_agro_payables_filters_current_schedule_and_files |
| Contas a receber | Agenda e arquivos por empresa | ManualAgroTests.test_agenda_exports_respect_company_permission_and_filter |
| Estoque | Saldo do titular, filtros e custo restrito | AgroStockTests.test_stock_exports_match_owner_filters_and_cost_access |
| Custos | CMV corrigido, resultado e histórico preservado | CostCorrectionTests.test_cost_changes_all_results_but_preserves_stock_and_snapshots |
| Despesas | Competência, categoria, API e arquivos | AgroExpenseTests.test_agro_accrual_report_api_and_exports |
| Comissões | Demonstrativos por titular e modalidade | ManualAgroTests.test_agro_statement_commercial_parts |
| Retiradas | Movimento financeiro e estorno | AgroBank.test_withdrawal_and_reversal |
| Fluxo de caixa | Arquivos próprios da Agro | ManualAgroTests.test_agro_cash_export |
| Indicadores | Dashboard, filtros, API, arquivos e consolidação | ManualAgroTests.test_dashboard_company e IntercompanyTests.test_group_dashboard_eliminations |
| Evolução | Períodos da empresa e visão gerencial | ManualAgroTests.test_dashboard_company e IntercompanyTests.test_group_commercial |
| CRM | Relatório de interações por empresa | CompanyOperations.test_release_interaction_report_and_request |
| Planejamento de compras | Emissor, permissões e ausência de movimentos | AgroPlanningTests.test_exports_permissions_issuer_and_no_movements |

### Verificação e pendências

O gerador comparou 165 rotas de origem, 272 rotas de destino e 4.011 itens
técnicos. Após aplicar parity_evidence.csv às rotas da Agro, há 14
implementadas, 118 implementadas com homologação pendente, 25 parciais,
7 ausentes e 1 de administração global. São classificações de rotas.
A matriz bruta permanece reproduzível com --check. O inventário técnico
ainda exige revisão por operação e contexto.

No laboratório, check passou e makemigrations --check --dry-run não indicou
alterações. A regressão intermediária de 384 casos teve 369 aprovados e 15
reservados ao navegador. A leitura dos PDFs e das planilhas sintéticas da
DRE confirmou CNPJ e resultado de cada titular. Repetir a regressão da
revisão final e a navegação em Chromium nos checks do PR antes da integração.

A próxima revisão funcional é a etapa 10. Ainda dependem de autorização a
conferência com histórico real, a configuração da origem e a ativação da
sincronização. Os testes sintéticos não representam aprovação para o corte.

## Etapa 10 — operações e alertas em 31/12/2026

O PR #291 parte da entrega do #290, commit 91e0842f5f0207d4adde3dc2d2fc6482d1f70d17.
A referência do 2.0 permanece 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.
Não houve alteração na origem. Ver a decisão e os limites na ADR 0195.

| Área | Implementação revista | Evidência do 3.0 |
|---|---|---|
| CRM | PRs #257, #258 e #259. Cadastro, edição, carteira, duplicidade, distribuição, recorrência, importação, histórico, WhatsApp, inativação e indicadores | CompanyOperations, WalletAccessTests e PreferencesTests |
| Despesas | Plano e regras por empresa, compra de consumo ou mista, competência, recorrência, classificação, pagamento, cancelamento, estorno, relatório e arquivos | AgroChartTests, AgroExpenseTests, ManualPurchaseTests e AgroReviewTests |
| Planejamento | PR #260 e adaptações de compras. Saldo, demanda, reposição, última compra, fornecedor, preço, seleção e cotação. Abertura do SKU da Agro pelo planejamento | AgroPlanningTests e ManualPurchaseTests.test_manual_supplier_quote |
| Notificações | PR #264 e ADR 0168. Regras, execução manual, horário, leitura, preferências, API e vínculos por empresa. Backup mantido na administração da Mercadovet | AgroAlerts, NotificationCompanyMigrationTests, AgroTitles e ManualAgroTests.test_agro_negative_margin_notification |

A migration notifications.0004_agro_operational_alerts cria a configuração
da Agro, com vínculo obrigatório à empresa 2. O processamento periódico
permanece interno. O Grupo não atualiza alertas nem emite pedidos ou
cotações. Não há nova tabela legada a transportar nem gravação reversa.

O inventário confronta 165 rotas de origem com 272 no destino e 4.015
itens técnicos. Ao aplicar as evidências por operação na Agro, são 14
rotas implementadas, 134 implementadas com homologação pendente, 11
parciais, 5 ausentes e uma de administração global. Restam rotas a
classificar em comissões, configurações, acesso inicial, senha e regras
comerciais e tributárias. Consultar as alternativas existentes antes de
classificar uma diferença de rota como ausência de funcionalidade.

Em PostgreSQL isolado, passaram os 40 casos focados e 231 da bateria
ampliada de 242, com 11 reservados ao navegador. A rodada de confirmação
incluiu instalação vazia, edição, alertas e compras, com 79 aprovados.
Há sobreposição entre as seleções. O check do Django e a verificação de
migrations passaram. Exigir regressão completa, navegador, laboratório,
migração histórica e CDC nos checks do PR. As conferências reais, a
infraestrutura de origem, a ativação da captura e o corte continuam sem
autorização. A próxima etapa é a revisão de acessos e configurações.

### Conferência de atualização do #291

O #290 foi integrado em e0ef20aa16e2596c0c56a17c9dfc7a54ce62a7ca com
as quatro verificações aprovadas. Os 1.341 testes incluem 76 de navegador.
Na primeira revisão do #291 o laboratório detectou novas permissões
automáticas e duas rotas cuja simulação não fornecia os parâmetros GET.
A tabela de alertas reutiliza a autorização existente, e o teste de rotas
agora usa RequestFactory. A verificação de histórico continua inalterada.

Passaram 26 testes específicos. O ensaio local em PostgreSQL atualizou uma
base sintética do #290 e reaplicou as migrations sem divergência nos 112
modelos originais. Confirmados o prazo da Agro, a separação do backup e a
ausência de permissões novas. A conferência histórica real continua pendente.

## Etapa 11 — entrada e configurações em 31/12/2026

O PR #292 depende do #291, revisão 1e9763f9134ba9c0f5a11724eeb9c6cb4835c2ba.
A referência da main continua 1f5bdaacc3941f3f66323458bb2a3999cedca4dd.
O catálogo CAPABILITIES conserva as 48 entradas originais e suas dependências,
mais a autorização de origem interempresas. A revisão das permissões
explícitas usa todo o catálogo de escolhas, com um mesmo funcionário em
dois CNPJs. Ver ADR 0196.

CompanySettingsTests verifica a entrada pela Agro, senha pessoal,
revogação de vínculos, restrições de menu, identificadores e revisão.
ConcurrentSettings verifica a disputa pela mesma revisão. As rotas
específicas de canais e tributação foram revistas com AgroConfigurationTests.
A configuração geral não substitui a autorização de recálculo fiscal.

Em PostgreSQL sintético a primeira bateria ampliada teve 173 aprovações em
175 testes, com dois reservados ao navegador. Rodar a regressão da revisão
final e os checks de navegador, histórico, laboratório e CDC antes de integrar.
Nenhuma migration nesta etapa.

A matriz revisada tem 165 rotas de origem, 272 no destino e 4.015 itens
técnicos. Para a Agro, 14 rotas implementadas, 140 implementadas com
homologação pendente, 8 parciais, 2 ausentes e uma de administração global.
As dez rotas ainda indicadas como parciais ou ausentes são de comissões.
As alternativas da Agro precisam de conferência por operação. As contagens
não demonstram homologação real, aprovação de todos os serviços ou
autorização para sincronização de produção.

A regressão do #292 reproduziu uma recusa indevida na edição de fornecedor
por comprador autorizado nos dois CNPJs. A correção mantém a sessão na Agro,
confere o segundo vínculo estrutural separadamente e revalida ambos na
gravação. O reteste de fornecedores, acesso, concorrência, produtos e matriz
passou nos 25 casos focados. A regressão completa da revisão anterior não
vale como aprovação da correção.

## Etapa 11 — conferência e histórico individual da Agro (#293)

Referência do 2.0 em apps/commissions/views.py, selectors.py e forms.py.
A conferência, o detalhe e os pagamentos agora têm rotas específicas da
Agro. A projeção do livro serve tanto à gestão quanto ao titular. A posição
de pagamentos continua por parceiro. Ver ADRs 0186 e 0197. Não há migration.

Na primeira rodada ampliada de 191 casos houve 189 aprovações e duas
reservas ao navegador. Os sete testes focados da revisão com pagamentos
passaram em PostgreSQL. A integração depende dos quatro fluxos do GitHub
na revisão que inclui o ajuste de fornecedores do #292.

A matriz com evidências registra 165 rotas de origem, 275 no destino
e 4.015 itens técnicos. Na Agro há 14 rotas implementadas, 143 com
homologação pendente, seis parciais, uma ausente e uma de administração
global. A rota ausente é commission_new. O lançamento na confirmação
da venda não comprova a inclusão posterior de um plano em venda já
confirmada. A revisão de equivalência funcional continua aberta.

## Inventário histórico — 31/12/2026

Origem #294 (6ed6d991fef31309765b47913614cc046b8e6dd0), integrada em fa805778e30b352166cd33e92fe073a2738119fb. Adaptação #295 sobre 14391a79bd61c58940c845b20ac8a3f77956b35a. ADR 0198. Livro por CNPJ e depósito, Grupo com a margem da DRE, documentos imutáveis, PDF, Excel e captura incremental de versões. Ensaio sintético de 86 modelos sem diferenças e 28 testes focados aprovados (incluindo carga com 1.001 SKUs, confronto físico, fornecimento entre competências e estorno). A validação com dados operacionais continua bloqueada.

## Etapa 11 — Vínculo de comissão após a venda, 01/01/2027

PR #296 sobre ff96f0412aef6a79b32035f990fce12272481adb. Referência da
main fa805778e30b352166cd33e92fe073a2738119fb. A ADR 0199 complementa os
PRs #279, #280, #281, #282 e #293. O inventário do #295 está preservado.

A comparação encontrou 167 rotas na origem, 279 no destino e 4.069 itens
técnicos de origem. A seleção de venda e a criação do primeiro plano ganharam
equivalentes da Agro. A ausência de rotas sem mapeamento não demonstra
equivalência integral. A verificação em ContextMatrixTests exige registro
de PR, teste e resultado para cada rota de comissões da origem.

| Fluxo revisado | Comportamento da Agro | Limite da comparação |
|---|---|---|
| Cadastro | Perfil, percentual e vínculo com usuário ativo da empresa | Alterar categoria preserva contratos anteriores conforme ADR 0183 |
| Painel | Saldo, débitos e pagamentos separados por parceiro | Indicadores acumulados e filtros de conferência têm apresentação própria |
| Condições e estornos | Ajustes registrados por revisão com liberação pelo principal efetivo | Recebimento e estorno são feitos no Financeiro |
| Pagamentos | Controle por parceiro com crédito, débito e saída bancária opcional | Sem rateio fictício de pagamentos por nota ou parcela |
| Mensal | Pagamento, completo e auditoria por parceiro e competência | A revisão por parceiro segue a ADR 0186 |
| Vínculo posterior | Contrato por venda, fechamento por data de registro e DRE por titular | Aguardando homologação em base autorizada |

A matriz de evidências mantém as cinco primeiras comparações como parciais.
Pendentes a homologação dos perfis e das diferenças funcionais com dados
autorizados. Nenhuma ativação de sincronização ou agendamento foi realizada.

No PostgreSQL sintético passaram 215 testes locais de vendas, comissões e
contexto empresarial. Os dois testes de navegador desse recorte são executados
na integração contínua. As quatro origens históricas passaram na primeira
execução do PR. Na cópia de fa805778 a comparação de 86 modelos retornou
zero diferenças. A captura lógica e o painel passaram em 30 testes. No
cenário de navegador a consulta final ao banco deve ocorrer depois da saída
do Playwright, mantendo a conferência do valor e da data de vínculo.

## Etapa 11 — apuração mensal e navegação, 02/01/2027

PR #297 sobre da4368bf76c2f581a1e0fd38b1f23c6b552c4ff3. A main permanece
em fa805778e30b352166cd33e92fe073a2738119fb. Mantidas as regras dos PRs
#279 a #282, #293 e #296. Ver ADR 0200. A conferência contra a árvore da
origem encontrou 167 rotas no 2.0, 280 no 3.0 e 4.069 itens técnicos de
origem. A matriz gerada identifica rotas. A classificação revisada, com
evidências de testes, é a de docs/parity_evidence.csv.

| Comparação na Agro | Resultado | Limite |
|---|---|---|
| Painel | Indicadores acumulados por parceiro e acesso pessoal pelo perfil ativo | Homologar apresentação e valores no mesmo corte |
| Mensal | Gestor e funcionário, seleção por situação, PDF e Excel, prévias e fechamentos em lote | Os três modelos completos ficam no fechamento individual do gestor |
| Cadastro | Bloqueio de troca de categoria com título aberto | Parcial. Contratos anteriores mantêm a base original |
| Ações | Acesso ao recebível conforme as permissões e revisão do plano | Parcial. Recebimentos e estornos têm origem única no Financeiro |
| Pagamento | Título vinculado, limite pelo saldo e permissão de estorno bancário | Parcial. Sem rateio de pagamentos por NF ou parcela |

Das 14 rotas de comissões, quatro estão implementadas, sete aguardam
homologação e três continuam parciais. A operação com dados reais permanece
bloqueada. O relatório do #295 passa a ter acesso direto pelo menu da Agro
e do Grupo. Na visão parcial do Grupo o acesso é restrito ao subtotal das
empresas autorizadas.

A execução local em PostgreSQL passou nos cinco primeiros cenários da
carteira, incluindo a comparação de uma consulta de um parceiro com outra
de 36 sem aumentar o número de consultas SQL, os valores do Grupo, o
isolamento pessoal, as exportações e a proteção do título aberto. O teste de
estorno bancário por permissão também passou. A matriz foi regenerada e
validada com --check. Conferir os resultados da regressão geral, Chromium,
laboratório, histórico e captura no commit do PR antes da integração.
