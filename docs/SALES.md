MVet Agro — Abra Devolução parcial ou total na venda manual, conferência do Bling ou relatório de vendas. Informe uma linha por vez e o valor líquido dos produtos, sem frete. Confira o imposto e o motivo antes de confirmar. O resultado muda na competência original. Para o último item, informe todo o valor líquido restante dos produtos. Em caso de erro, estorne a última devolução ativa com justificativa. Enquanto houver devoluções ativas, o cancelamento integral e a correção manual de custo ficam bloqueados. ADRs 0129 e 0130.

## Recebimento opcional da Agro

Vendas confirmadas, manuais ou do Bling, admitem registro explícito de um título em Financeiro → Contas a receber. Não há lançamento automático. Para cancelar uma venda com baixas, estorne os recebimentos antes. Ver ADR 0127.

## MVet Agro — vendas manuais

Selecione MVet Agro e abra Vendas manuais. Use Nova venda, informe canal, depósito, produtos, valores e regra tributária ou imposto manual. Salve e revise. A confirmação baixa o estoque da Agro na data de hoje. O relatório usa a data comercial. Vendas do Bling continuam na conferência de documentos.

O master pode corrigir o CMV na venda confirmada após conferir a prévia. Mudanças de alíquota seguem a vigência da regra da Agro. Cancelar venda exige motivo e devolve todos os componentes consumidos. Estorne antes qualquer cobertura interempresas ativa. O recebível é opcional. A confirmação usa a comissão configurada no canal conforme ADR 0128.

## Vendas — correção individual do imposto (19/10/2026)

Corrigir venda oferece manter tratamento atual, informar nova alíquota ou informar valor direto do imposto. Master pode aplicar inclusive zero, com motivo e histórico antes/depois; usa SaleCorrection e as proteções PostgreSQL existentes. A alíquota específica utiliza a base histórica (receita incluindo ajuste gerencial ou produtos menos desconto), já considerando as correções da tela. Sem base histórica, usar valor direto. Valor manual fica fixo; alíquota específica acompanha futuras correções da base. Alteração geral da regra não sobrescreve correções individuais. Não altera outras vendas, CMV ou estoque. DRE e relatórios refletem a correção na data original. ADR 0047.

# Vendas — Fase 3
Novo pacote (ADR 0029): vendas e recuperações podem deixar estoque negativo pelo último custo local conhecido, exigindo referência explícita quando ausente. CMV permanece histórico; diferenças de reposição aparecem separadamente no resultado da empresa. Regra tributária válida para a data comercial é sugerida e pode ser trocada. Substitui a exigência de saldo suficiente descrita nas fases históricas abaixo.
Implementação: `apps/sales`. Entrega e evidências de validação no [PR #12](https://github.com/andreiruck-max/mvet/pull/12).

## Uso
1. Em Vendas, administrador cadastra canais e regras tributárias (alíquota, base e vigência). Nenhuma alíquota é presumida.
2. Nova venda: data comercial, NF/série, canal, estoque e valores totais. O estoque físico padrão é sugerido; pode ser trocado para Full ou outro cadastro. Valores opcionais podem ser zero. Em Configurações, escolha o estoque padrão; em Produtos e estoque → Locais, adicione quantos estoques precisar.
3. Buscar SKU/nome, selecionar produto e informar quantidade; adicionar linhas conforme necessário. Busca informa saldo no local selecionado e custo apenas com permissão.
4. Salvar e revisar: rascunho ainda não movimenta estoque. Editar permite corrigir os dados.
5. Confirmar: valida saldo, grava custo e composição, baixa os produtos/componentes e calcula imposto e margem em uma transação.
6. Taxas extras: adicionar linhas com descrição e valor em reais, como MDR ou antecipação. Somadas aos custos da venda; evitar duplicação no campo Taxas.
7. Cancelar: motivo obrigatório; devolve quantidades e valores efetivamente consumidos. Venda e movimentos permanecem no histórico.

## Datas e custo
Data comercial entre o corte e hoje. Baixa física na data atual da confirmação; custo médio atual, explicitamente informado na tela. Não existe reconstrução retroativa de custo. A DRE futura utilizará a data comercial e somente vendas confirmadas. Ver ADR 0008.
CMV por item é soma dos valores reais baixados; custo unitário snapshot é CMV/quantidade (6 casas). O último consumo absorve resíduo de valorização. Kits não têm estoque próprio; composição efetivamente consumida é vinculada por SaleConsumption a StockMovement.

## Cancelamento
Permitido ao usuário com `operate_sales`, sem depender de `operate_stock` ou `view_costs`. Repõe componentes originais mesmo se o kit mudar ou ficar inativo. Valor devolvido é histórico; média atual é recalculada sobre saldo atual mais devolução. Não restaura média antiga sobre compras posteriores.
Cancelamento integral é idempotente. Rascunho cancelado não movimenta. Não há exclusão de venda, edição genérica após confirmação ou estorno genérico de operação vinculada a venda.

### Recuperação de cancelamento por engano
O master encontra **Recuperar venda / corrigir taxa** nos detalhes da venda cancelada com estorno. Informe a taxa correta e o motivo. A ação preserva NF, série, data comercial, CMV, imposto e vínculo Bling, refaz a saída de estoque hoje pelo valor histórico e devolve a venda ao dashboard, DRE, relatório e exportações na data original. Não é necessário importar novamente. O histórico de recuperação mostra valores anterior/novo e os movimentos preservados.

Recuperação exige estorno consistente e saldo/valor suficientes no depósito. Produtos/depósitos inativos, divergência ou situação não autorizada no registro Bling, e qualquer título financeiro histórico vinculado bloqueiam a ação. Rascunho cancelado não pode ser recuperado por essa rotina. Reenvio não duplica estoque. Uma venda recuperada pode ser cancelada novamente. ADR 0028; migrations aditivas 0008/0009.
Não há recebíveis/liquidações nesta fase. A Fase 5 deve adicionar bloqueio/tratamento explícito de vínculos financeiros antes de habilitar pagamentos dessas vendas. Devolução parcial é evolução futura.

## Resultado individual
Receita = produtos − desconto + frete recebido.
Contribuição = receita − CMV − frete pago − taxas − imposto − DIFAL − comissão − outros custos variáveis − taxas extras.
Percentual = contribuição/receita × 100; indefinido para receita zero. Contribuição negativa: MARGEM NEGATIVA. Abaixo do limite da empresa: ALERTA. Limite salvo na confirmação. Não é EBITDA.

## Tributos
Selecionar explicitamente regra válida na data comercial, ou valor manual com motivo (inclusive zero). Base: receita operacional ou produtos menos desconto. Imposto arredondado em centavos, HALF_UP. Snapshot conserva nome, ID, alíquota, base, valor e override/motivo. Regras e canais podem ser editados/inativados, sem exclusão pela interface.

### Edição de alíquota e recálculo autorizado
Em Regras tributárias → Alíquota e vigência, informe nova alíquota, base, data de início e motivo. A vigência inicial da regra permanece preservada.
- Data anterior a hoje: recalcular vendas confirmadas da regra desde a data escolhida até a próxima vigência já cadastrada. Inclui vendas já lançadas dentro desse período, inclusive hoje.
- Hoje ou futuro: preservar vendas já confirmadas. Próximas confirmações usam a alíquota aplicável à data comercial.
- Impostos manuais e vendas canceladas ficam preservados; rascunhos serão calculados ao confirmar.
- Cada recálculo aparece no detalhe da venda, com valor anterior/novo, vigência, usuário e motivo. CMV e estoque não mudam. Margem reflete o novo imposto.
- Alterações sucessivas de mesma data preservam histórico; prevalece a mais recente para novos cálculos.
Ver ADR 0009, que substitui a regra anterior de imutabilidade absoluta do imposto.

## Integridade e permissões
Mutex PostgreSQL compartilhado com estoque/cadastros; locks de produto em ordem de ID; tudo atômico. Confirmação/cancelamento repetidos não duplicam movimentos. UUID identifica criação e rejeita payload divergente. Revisão protege rascunho contra edição perdida/confirmar versão obsoleta.
NF/série têm constraint única, incluindo canceladas. Espaços externos são removidos; letras normalizadas; valores inteiramente numéricos perdem zeros à esquerda. Séries distintas são aceitas.
PostgreSQL bloqueia alteração/exclusão de consumos e snapshots históricos via triggers, com exceção explícita para recálculo tributário vinculado a SaleTaxRevision imutável. Não há editor transacional no admin. Auditoria cobre rascunho com itens, confirmação, cancelamento, canais e impostos.
`operate_sales`: lançar, editar rascunho, confirmar, cancelar, consultar valores informados. Não exibe CMV, custo, margem ou agregados. `view_costs`: consulta de custo/margem individual; não concede lançamento. `manage_configuration`: canais/impostos. API de resultado exige `view_costs` (403 sem permissão). Relatórios consolidados seguem para Fase 7 com permissão própria.
Listagem paginada em 30, pesquisa NF/SKU/nome, canal/estoque/status/datas/períodos e ordenação. Sem somatórios financeiros para perfil operacional.

## Atualização — vendas sem NF e master (ADR 0016)

Nova venda é independente do Bling. NF opcional; várias vendas sem NF recebem referência interna distinta. Unicidade por NF/série permanece para documentos preenchidos.

Master salva rascunhos sem preencher campos comerciais. Data vazia usa hoje; valores vazios usam zero; sem regra tributária ou imposto informado registra override zero auditado. Produto selecionado com quantidade vazia usa 1. Canal, estoque e itens podem ficar pendentes apenas em rascunho; confirmação exige contexto completo, quantidade positiva e saldo. Outros usuários mantêm validações usuais.

Campo do master Receita líquida operacional ajustada determina um ajuste separado, antes de CMV, impostos e demais custos. Valor é usado também no recebível, indicadores, DRE e Excel/PDF; não é o repasse líquido do marketplace. Motivos de imposto/ajuste podem ser omitidos pelo master, recebendo texto padrão na auditoria. Corrigir venda já confirmada continua exigindo fluxo rastreável, sem sobrescrever snapshots.

## MVet 1.5
Confirmação consome quantidade e custo médio do depósito gravado na venda, inclusive componentes de kits. Canal Mercado Livre não identifica por si só Loja ou Full: conferir o depósito antes de confirmar. CMV já confirmado permanece imutável. Cancelamento devolve ao mesmo local pelo valor original.

## Atualização de 25/09/2026 — ADR 0022
Novas vendas não geram contas a receber; títulos anteriores e liquidações são preservados. Compras/despesas continuam gerando contas a pagar. Bling: topo compacto, atalho ao relatório, sugestões Full/demais lojas configuradas em Conexão Bling, valores monetários com duas casas e zeros iniciais, frete recebido e pago sugeridos iguais ao valor da nota e editáveis. Desconto manual em zero quando não fornecido pelo contrato. Confirmação pelo botão, sem caixa genérica; finalidade ausente ainda exige declaração. Imposto pela regra tributária, sem campos manuais na conferência.
# Corrigir lançamentos já confirmados
Master: abra a venda e clique em **Corrigir valores da venda**. Informe os valores e o motivo. Dashboard, DRE e relatório passam a usar a correção na data original; estoque não se movimenta novamente e CMV fica preservado. Mudança de receita recalcula imposto automático pela alíquota histórica. Histórico manual de imposto e taxas extras discriminadas permanecem nos fluxos existentes; este formulário altera os campos exibidos nele.

Se cancelou por engano, use **Recuperar venda cancelada** na venda existente, revise a taxa e depois faça as demais correções. Não exclua a NF nem tente importar outra venda com o mesmo número/série. A recuperação exige nota externa autorizada e sem divergência e preserva a cadeia de estornos. Ver ADR 0031.

## Correção auditada do CMV — 15/10/2026

Master: abra a venda confirmada → **Corrigir CMV** → informe custo correto por unidade vendida e motivo → **Conferir correção** → **Confirmar correção do CMV**. Kits usam custo de um kit completo. Prévia mostra custo anterior/novo, CMV total e contribuição. Resultado é corrigido na data da venda em dashboard, DRE, relatórios e exportações. Original e histórico ficam preservados. Não altera o estoque atual, impostos ou financeiro; eventual erro do saldo/custo atual deve ser conciliado separadamente. Cancelamento exclui do resultado; recuperação mantém a correção. ADR 0044.

## Transição MVet 3.0
Canais, regras, alterações de alíquota e revisões tributárias têm empresa proprietária
(ADR 0073). Permanecem restritos à Mercadovet até contextualização dos serviços.

Correções comerciais, revisões de CMV e recuperações também possuem empresa
proprietária no laboratório 3.0 (ADR 0077), preservando snapshots e vínculos antigos.

## MVet 3.0 — regras tributárias próprias
Regras e versões possuem proprietário independente; nomes iguais não significam
tributação compartilhada. Cálculo/sugestão usam a empresa da venda. Telas e campos
primários não oferecem regras da Agro, e o banco impede trocar empresa de regra
ou vincular versão tributária de outra empresa. A operação secundária ainda está
bloqueada até completar o isolamento do módulo (ADR 0087).

Canais têm nome único dentro da empresa, podendo repetir o nome em outro CNPJ.
Seu proprietário é imutável e o comissionado vinculado deve pertencer à mesma
empresa, com validação no PostgreSQL. Seletores e correção de venda primários
filtram canais da Mercadovet. Operação da Agro continua bloqueada (ADR 0088).

No 3.0, o PostgreSQL confere a empresa dos vínculos da venda: canal, regra
tributária, comissionado, saída/estorno e movimento usado em cada consumo.
Um rascunho pode continuar com os campos opcionais vazios. Uma divergência de
proprietário impede o lançamento sem alterar a venda ou o CMV anterior (ADR 0089).

No laboratório 3.0, o master pode abrir **Empresas → Tributação das vendas** na
linha de uma empresa inativa, cadastrar sua regra, editar seus dados e informar
uma nova alíquota com data de vigência. Confira o nome da empresa no cabeçalho.
O percentual da lista é o vigente hoje: mudanças futuras aparecem no histórico
e só entram no cálculo na data escolhida. Não são copiadas alíquotas da principal.
Na Mercadovet continuam valendo as permissões de tributação e recálculo retroativo.

No detalhe da venda, quem pode consultar vendas e estoque vê a seção **Saída sem
saldo próprio** quando faltou mercadoria própria no depósito. Cada linha identifica
o SKU físico, inclusive o componente de um kit, a quantidade que saiu e a parte
que excedeu o saldo disponível naquela saída. Uma venda de 3 unidades iniciada
com saldo de −2 mostra 3 unidades descobertas. Uma reposição de terceiro não muda
essa medida histórica. O cancelamento identifica a saída estornada. Recuperar a
venda ou corrigir o depósito passa a mostrar os movimentos da nova saída.

Na mesma tabela, **Item vendido** identifica a linha comercial pelo SKU gravado
na confirmação e pelo identificador do item. **SKU movimentado** identifica
a unidade física que saiu. Um produto vendido avulso e também dentro de um kit
pode aparecer nas duas linhas. O estorno, a recuperação e a troca de depósito
propagam o vínculo de cada movimento com seu consumo original. Para saídas
históricas sem vínculo explícito, “Linha de origem a conferir” indica que as
evidências disponíveis não distinguem as linhas.

**Origem do fornecimento** permite identificar, por documento ou referência, qual
empresa forneceu parte das unidades que saíram sem saldo próprio. Abra a venda
confirmada, escolha a saída, a fornecedora e a quantidade. O quadro mostra o
descoberto original, as unidades já identificadas e o restante a identificar.
O histórico conserva a referência, o responsável e o motivo de cada estorno.
Uma compra posterior de terceiro pode recompor o saldo físico e preservar a
origem em aberto. A venda cancelada ou com depósito corrigido exibe a alocação
anterior como histórica. Uma nova saída exige sua própria identificação.

No vínculo da empresa vendedora, o funcionário precisa das permissões de consulta
de vendas, consulta de estoque e registro de origem. Para escolher a fornecedora
também precisa de vínculo ativo com consulta de estoque nessa empresa. O master
pode identificar uma empresa cadastrada e inativa no laboratório. Só a empresa
que fez a venda recebe o registro de origem. O fornecimento fiscal, a troca de
propriedade e os títulos têm lançamento próprio.

### Conferir NF de fornecimento

Em **Origem do fornecimento**, abra **Conferir NF de fornecimento** na origem
ativa. Informe a chave da NF-e importada pela compradora, a posição da linha
na conferência e a quantidade. A tela mostra o custo provisório da saída
original, o custo de aquisição daquela quantidade e a diferença na competência
da venda. A emissão da NF pode cair em outro mês. Uma revisão manual anterior
aparece como aviso para conciliação.

A conferência exige consulta de custos e operação de compras no CNPJ da venda.
O XML precisa identificar as duas empresas, o SKU físico, o depósito e os
valores. Uma NF de entrada própria identifica a fornecedora pela contraparte.
A prévia pode ser repetida e mantém a quantidade em aberto para regularização.

05/12/2026 — A conferência da NF permite vincular uma quantidade à origem e à linha fiscal. O histórico conserva o custo conferido e permite estorno com motivo. O vínculo consome o saldo documental de ambos. A transferência de propriedade e a apropriação na DRE permanecem pendentes.

### Regularização do fornecimento documentado

Em Origem do fornecimento, o master pode transferir a quantidade vinculada
da fornecedora ativa à compradora, no mesmo depósito. O lançamento exige
saldo próprio na fornecedora e a mesma revisão da nota conferida. O livro
preserva os dois movimentos na data da operação. A revisão do CMV é ligada
ao item vendido e reconhecida na data da venda. O extrato da DRE exclui
somente a variância da perna da compradora já apropriada integralmente no CMV.
O estorno com motivo reverte as duas pernas e a revisão na mesma transação.
Movimentos posteriores exigem estorno em ordem inversa.

Quando a variância do recebimento difere do custo ainda a regularizar,
a operação é desfeita e exige conciliação das reposições intermediárias.
Vendas com correção manual de CMV também exigem conferência individual.
A geração de parcelas da NF segue pendente. A restrição de ativação da
segunda empresa continua vigente neste estágio do projeto.

## MVet Agro ativa no laboratório 3.0

Em **Contexto empresarial**, selecione **MVet Agro**. Quem administra canais nessa empresa pode abrir **Canais de venda da Agro**, cadastrar, editar e inativar canais. Não há seleção de comissionados da Mercadovet. Quem administra impostos da Agro pode abrir **Regras tributárias da Agro**, inclusive para manter as regras preparadas antes da ativação.

Para mudar o percentual ou a base, use **Alíquota e vigência** e informe o motivo. Datas anteriores a hoje exigem permissão de alteração retroativa na Agro. Confira o histórico para ver alíquotas futuras. Os cadastros não habilitam a confirmação de vendas da Agro (ADR 0116).

### Preparar uma saída da Agro

Na fila de vendas da Agro, abra uma nota pendente e confira os vínculos e unidades. Selecione canal, depósito e regra vigente na emissão. Confira desconto e frete recebido. Informe frete pago, taxas e DIFAL, inclusive quando forem zero. Salve para ver a estimativa de imposto e a diferença entre receita e total fiscal. O imposto considera a versão da regra na data da emissão. Frete pago, taxas e DIFAL ficam registrados separadamente e não reduzem a base.

A estimativa retrata o último salvamento. Salve novamente após revisar uma regra. Mudanças comerciais na NF-e invalidam a sugestão anterior. O documento continua pendente e não participa da DRE, das comissões, do financeiro ou do estoque.

### Identificação da nota de venda no MVet 3.0

A migração 0028 substitui o índice global por um índice único de empresa, número e série para vendas com número de NF. Uma venda cancelada continua reservando a numeração na própria empresa. Vendas manuais sem número continuam permitidas.

### Confirmar e cancelar saídas Bling da Agro

Na empresa Agro, abra a saída pendente na fila do Bling. Salve a preparação e confira os valores, inclusive diferenças entre receita e nota. Use “Confirmar venda e baixar estoque da Agro”. Se algo mudou, salve novamente antes de confirmar. São necessárias as permissões de conferir e aprovar Bling, operar e confirmar vendas.

A saída ocorre hoje no depósito escolhido. A venda e o imposto seguem a emissão. A baixa permite saldo negativo quando já existe referência de custo local da Agro. Se não houver histórico, confira o recebimento da compra no depósito. O sistema não usa o custo da Mercadovet por aproximação.

Em “Com venda vinculada”, abra a nota para consultar a venda ou cancelar com motivo e permissão de cancelamento. O cancelamento devolve os itens ao depósito de origem, preserva a vinculação e não cancela a NF-e no Bling. A venda não cria título nem comissão automática na Agro.

### Relatório de vendas da Agro

Selecione a Agro em Contexto empresarial e abra Relatório de vendas da Agro. O relatório começa no mês corrente, em ordem de emissão. Para informar datas, escolha Personalizado. Filtre por canal, situação, número da nota, cliente ou SKU. Abra Produtos para conferir quantidades e o nome gravado na venda. A consulta pelo SKU considera a venda completa, uma única vez.

Canceladas preservam os valores originais para conferência e ficam fora dos totais. O faturamento segue a emissão, independentemente de recebimentos. O relatório exige acesso a relatórios de vendas na Agro. Custos, margem, abertura da nota do Bling e exportação dependem das respectivas permissões. Excel e PDF incluem todas as vendas filtradas até os limites de 10.000 e 2.000 linhas, respectivamente.

### Regularizar vendas da Agro com NF da Mercadovet

No contexto da Agro, importe a NF da Mercadovet, confira os produtos e selecione o depósito da saída. Se houver estoque negativo, o administrador verá a proposta de cobertura antes de transferir. Confira as vendas, quantidades e diferenças. Volte sem confirmar se a proposta não corresponder à operação. A ordem é a de lançamento das saídas no estoque. Uma nova movimentação exige revisar a prévia.

O custo efetivo e a contribuição são revistos na data de cada venda. O CMV original é preservado. A transferência não cria recebíveis na Mercadovet. Lance as duplicatas na Agro separadamente. Para cancelar uma venda já coberta, estorne antes a transferência, respeitando movimentos posteriores e pagamentos.

## MVet Agro — consulta geral

Em Vendas → Todas as vendas, escolha a origem manual ou Bling ou mantenha
ambas. O detalhe preserva os filtros no retorno e mostra a quantidade
remanescente após devoluções. Para operar, abra a tela de origem.
O resultado individual considera o CMV efetivo da venda. Consulte a DRE
para apurar os efeitos dos estornos e devoluções por competência (ADR 0180).

### 29/12/2026 — Recuperação de vendas da Agro (#277, ADR 0181)

Em Vendas → Todas as vendas → venda cancelada → Recuperar venda, o administrador
pode desfazer um cancelamento indevido com estorno íntegro. Só a taxa pode ser
corrigida. Mantém competência, CMV e vínculo fiscal e recalcula a comissão de
lucro. Bloqueia histórico financeiro e vínculos incompatíveis. Migração sales 0036.

## Agro — correções de venda confirmada

Em Vendas → Todas as vendas, abra uma venda e selecione Corrigir venda ou
Corrigir CMV. Também é possível abrir o histórico pela venda manual, nota
importada ou relatório. Informe o motivo. Para corrigir CMV, confira a prévia
e confirme. A contribuição prevista inclui a comissão recalculada do parceiro.

A receita muda pelos valores de produtos, desconto e frete recebido. Revise
frete pago, taxas, DIFAL e outros custos separadamente. Para imposto escolha
manter o tratamento atual, fixar alíquota ou informar valor. Uma mudança de
depósito gera movimentos na data atual. O resultado da venda permanece na
competência original. Consulte a ADR 0182 para bloqueios e regras de comissão.
