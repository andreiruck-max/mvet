04/11/2026 — Compras manuais e Bling: frete pago à transportadora fora da nota é rateado nos itens de estoque sem modificar a NF ou as parcelas do fornecedor. O pagamento da transportadora é registrado separadamente no financeiro. ADR 0052.

## Compras — pesquisa e grupos de categorias (16/10/2026)

Categoria sem estoque permite pesquisar por código, nome ou grupo, sem diferenciar acentos/maiúsculas. Plano apresentado com títulos de grupos em negrito e subcategorias selecionáveis; níveis intermediários identificados pelo caminho do grupo. Pesquisa preserva a escolha atual, é independente por item e funciona também em linhas adicionadas na compra manual. Conferência Bling e rascunho manual compartilham o seletor. Cálculos e classificação histórica preservados.

## Conciliação e visualização — 09/10/2026
Compras e parcelas compartilham navegação por abas. A primeira visão apresenta documentos; a segunda, vencimentos e pagamentos. Resumos mensais e por fornecedor mostram saldo em aberto, contagem e valor médio. Não somar o total da NF novamente a cada parcela.
Divergências de parcelas ou composição fiscal mostram total informado, total da nota e diferença exata a mais/a menos. Prévia do rascunho usa centavos inteiros; validação Decimal no servidor permanece obrigatória. Nenhuma divergência é ajustada automaticamente.

# Compras e fornecedores — Fase 4

## Atualização 09/10/2026 — desconto por item e cadastro na importação

Cada linha tem **Desconto total deste item (R$)**, aplicado somente àquela linha. Na promoção de um único produto, informe ali o total do desconto para toda a quantidade comprada. Não repita esse valor no desconto geral. O subtotal exibido é bruto; total financeiro deduz descontos dos itens e desconto geral, somando frete/custos. Encargos e desconto geral remanescentes são rateados sobre as bases líquidas (ADR 0032), substituindo a base bruta descrita na regra original abaixo. Preço externo já líquido não deve receber o desconto novamente. Compras confirmadas e seu histórico não são recalculados pela atualização.

Na conferência Bling, marque **Cadastrar novo fornecedor com os dados da nota**, revise os campos preenchidos e importe. Cadastro e compra são salvos juntos; erro desfaz ambos. CPF/CNPJ já existente exige selecionar o fornecedor cadastrado. Telefone/e-mail só são sugeridos quando vierem no documento consultado; notas antigas podem precisar de Atualizar dados do Bling para receber esses campos.

## Evolução de 06/10/2026 — ver ADR 0025

- Nas filas de notas Bling: marcar notas ou escolher todas as não importadas do filtro, abrir **Ignorar / modificar em massa**, revisar e aplicar. Reabrir desfaz a retirada da fila. Documentos vinculados não são alterados.
- No item importado, **Movimentar estoque** é o padrão. **Cadastrar produto e movimentar estoque** permite definir SKU, nome no MVet e unidade durante a criação do rascunho, com as permissões de cadastro existentes. Código externo vazio não impede esse fluxo.
- **Somente financeiro — sem estoque** mantém o valor no total/parcelas sem exigir produto. Escolher categoria por item; exemplo embalagens em despesa operacional, uso pessoal em categoria patrimonial apropriada. Categoria ausente fica a classificar. Essa opção também existe no rascunho manual.
- O rateio conserva o total entre valores incorporados ao estoque e valores sem estoque. Despesa pessoal/embalagens não aumenta o custo dos produtos de revenda. Conferir categoria antes de confirmar; após confirmação os itens são imutáveis.
- Em nota de bonificação x910, escolher **Bonificação sem financeiro** e conferir explicitamente o documento. O valor fiscal permanece, mas o total a pagar e valor de entrada são zero. Não gerar parcelas; frete/custos efetivamente cobrados são lançamentos separados. Recebimento pondera o custo atual por depósito sem alterar CMV passado.
- Compra exclusivamente financeira não exige receber mercadoria para gerar obrigações; confirmar já gera parcelas. Se concluir o recebimento, não cria movimento vazio de estoque. Não lançar novamente como despesa avulsa: a DRE já considera sua classificação e o financeiro já contém suas parcelas.

As regras abaixo descrevem a base original; itens somente financeiros e bonificações obedecem às exceções acima. Migrações mantêm compras anteriores como normais e estocáveis, sem recalcular histórico.

Implementação: `apps/purchases`. Operação manual; evidências de validação no pull request da fase.

## Uso
1. Compras → Fornecedores → Novo fornecedor. Razão social/nome obrigatório; CPF/CNPJ opcional, normalizado sem pontuação e único quando informado. Cadastro permite contato, telefone, e-mail, observações e inativação. Não há exclusão de fornecedor pela interface.
2. Nova compra: fornecedor, NF/documento e série, data, estoque de destino, desconto, frete e custos de aquisição.
3. Buscar produtos por SKU/nome e informar quantidade e preço unitário. Aceita produtos simples; kits virtuais são vendidos por composição, não comprados como estoque físico.
4. Adicionar parcelas e vencimentos. A soma deve fechar o total da compra. É possível salvar rascunho sem parcelas para conferir e completar depois.
5. Salvar e revisar os valores e rateios. Confirmar compra registra o compromisso; ainda não movimenta estoque ou caixa.
6. Ao chegar a mercadoria, informar data e confirmar recebimento integral. A entrada atualiza quantidade por local e custo médio global por produto, sem modificar vendas anteriores.
7. Para enviar mercadoria ao Full ou outro depósito: Movimentações → Movimentar estoque → Transferência → produto, origem, destino, quantidade e motivo. Link também disponível na compra recebida para quem tem permissão de estoque. Transferência conserva quantidade global, valorização e média.

## Valores e rateio
Subtotal de cada item = quantidade × preço unitário, arredondado HALF_UP em centavos. Total = soma dos subtotais − desconto + frete + outros custos de aquisição.
Ratear o total final proporcionalmente aos subtotais, em centavos, pelo método dos maiores restos; desempate pela ordem dos itens. A soma dos valores incorporados é exatamente o total da compra. O custo unitário com rateio tem seis casas e é informativo; o livro recebe o valor alocado exato, sem multiplicar de volta um unitário arredondado.
Itens gratuitos recebem valor zero. Se todos os subtotais forem zero, só é possível receber uma compra de total zero (sem parcelas). Custos positivos sobre base inteiramente zero exigem corrigir os valores dos itens.
Desconto não pode exceder os produtos. Juros de financiamento e multas não devem ser lançados como custo de aquisição: tratamento financeiro na Fase 5.

## Estados e integridade
- DRAFT: editável, sem estoque, parcelas apenas planejadas.
- ORDERED: valores/itens/parcelas congelados; obrigações pendentes; ainda sem estoque.
- RECEIVED: movimento PUR_RECEIPT ligado a cada item, atores/datas e snapshots preservados.
- CANCELLED: motivo, ator, horário e eventual PUR_RETURN; registros permanecem.
UUID evita criação repetida; revisão impede edição perdida; confirmação/recebimento/cancelamento são idempotentes. Documento/série únicos por fornecedor, inclusive canceladas. Números normalizados removem zeros à esquerda.
Transações usam o mesmo mutex e ordem de locks do estoque/vendas. Triggers PostgreSQL bloqueiam alterações indevidas dos históricos e valores das parcelas. Não há edição transacional pelo admin.

## Datas e cancelamento
Data da compra entre o corte e hoje. Recebimento entre a data da compra e hoje e não anterior a movimentos já registrados nos produtos. Não reconstruir custo retroativamente.
Rascunho ou compra confirmada podem ser cancelados com motivo, cancelando suas parcelas. Compra recebida só pode ser cancelada se o recebimento ainda for a última operação efetiva dos produtos. Transferências, saídas ou novas entradas posteriores bloqueiam o cancelamento; estornar operações posteriores quando tecnicamente seguro antes de cancelar. Não apagar ou recalcular vendas para forçar cancelamento.
A reversão restaura quantidade, valor e média anteriores em ordem inversa dos movimentos. Recebimento parcial e devolução parcial são evoluções futuras.

## Parcelas e financeiro
PurchaseInstallment guarda número, vencimento, valor, observação e status. Vencida é apresentação derivada da data; não depender de tarefa noturna. Compromissos de rascunhos não entram nos totais abertos. Parcelas não multiplicam o total comprado.
**Pagamento integrado na Fase 5.** Confirmar compra cria título por parcela; abrir o vínculo permite marcar como pago parcial/integralmente, escolhendo conta/data e diferenças explícitas. Situação e saldo pendente derivam do título. Cancelamento da compra exige estornar liquidações ativas primeiro. Compras anteriores ao corte com pendências devem ser lançadas como abertura financeira, não como nova aquisição de estoque. Ver FINANCE.md.

## Consulta e permissões
Listagens paginadas, pesquisa documento/SKU/nome, fornecedor, estoque, estado, períodos de compra e vencimento, pendentes/vencidas. Datas de vencimento são filtradas sobre a mesma parcela.
`operate_purchases`: cadastros, compras, compromisso, recebimento, cancelamento; consulta de valores individuais necessários à operação. Não concede margem, DRE, bancos ou custo médio global. Transferência exige `operate_stock`.
`view_purchase_reports`: totais, quantidade de compras, ticket médio, última compra, obrigações abertas e histórico de preços recebidos por fornecedor, sem escrita. API `/api/v1/fornecedores/<id>/resumo/` exige essa permissão.
Perfis iniciais ADMINISTRADOR e FINANCEIRO recebem as duas permissões; GERENCIAL recebe relatórios. Migration adiciona somente essas novas permissões aos perfis existentes; demais concessões são preservadas. VENDAS_OPERACIONAL e ESTOQUE não ganham acesso a compras.

MVet 1.5: recebimento pondera custo médio apenas do depósito recebedor; transferência conserva valor e pondera destino. Cancelamento preserva valor original e referência local de custo. Ver ADR 0019.

## Integração Bling — 28/09/2026
Compras → Importar notas do Bling. Consultar Registradas e Autorizadas conforme o cadastro no Bling. Na conferência, selecionar fornecedor com CPF/CNPJ correspondente, depósito, produtos e revisar composição/parcelas. Importar gera rascunho sem estoque nem caixa. Completar parcelas ausentes em Editar; confirmar compra, receber mercadoria e baixar pagamento permanecem etapas separadas. Reconsultar não duplica nem cancela compras locais. Ver ADR 0023 para campos suportados e validações.

## Compras a pagar — 29/09/2026
Filtros compactos em Compras e Compras a pagar. Relatório por parcela com data da compra, NF, fornecedor, número/quantidade de parcelas, vencimento financeiro atualizado, saldo a pagar, produtos e acesso à baixa. Linhas alternam tonalidade. Padrão: pendentes de hoje em diante, sem limite final arbitrário; datas passadas ficam apenas no histórico, sem alerta ou classificação de atraso nesta tabela. Histórico acessível por Todas as datas/Personalizado e situação Pagas/Todas. Nada é excluído ao pagar. Total geral e agrupamentos por mês do vencimento e fornecedor usam o saldo restante de todas as páginas do filtro. Exportação usa o mesmo padrão.

## Compras Bling — unidade local e rejeição (29/09/2026)
Unidade cadastrada no MVet prevalece; quantidade e preço da nota mantidos sem conversão. Rejeitar nota retira documentos sem compra vinculada das pendências; filtro Rejeitadas permite reabrir. Reconsulta preserva rejeição. Compras existentes seguem cancelamento próprio. Ver ADR 0024.

## Custo fiscal por produto — MVet 2.0, 19/11/2026

Na conferência do Bling, revise NCM, IPI e ST da NF por item. Informe ST/DIFAL **adicionais, fora da NF**, uma linha `NCM=valor`, por exemplo `85437092=510,82`. Não repita imposto já incluído no documento. Use **Calcular prévia dos custos** para ver fornecedor, tributos externos, custo total e unitário por SKU antes de salvar. Créditos tributários recuperáveis ficam separados e reduzem o custo; confira com a contabilidade e marque a revisão antes de confirmar.

O rascunho manual permite revisar esses componentes. XML validado preenche também componentes fiscais e acessórios; divergência fiscal não é absorvida automaticamente. Para componente não classificado, regularize a conferência documental. Valor devido ao fornecedor permanece o da NF. Títulos fiscais externos são registrados separadamente pela compra confirmada, com credor e vencimento, sem pagamento bancário. O frete externo mantém seu comportamento anterior.

Referência sintética dos sete itens informados: produtos 3.736,50 − descontos 186,82 + IPI 210,56 = fornecedor 3.760,24; + ST externo 534,34 + DIFAL 11,20 = aquisição 4.305,78. Custos por linha: 834,00; 2.377,20; 266,83; 145,83; 157,16; 455,12; 69,64. Identificadores de teste não são SKUs validados em produção. XML original e causa documental da diferença histórica de 23,74 ainda precisam ser conferidos; não existe ajuste automático.

ADR 0061 descreve limites e garantias. Compras confirmadas/recebidas permanecem imutáveis. Histórico, médias por depósito e CMV das vendas anteriores não são recalculados.

## Recebimento direto do rascunho
Após importar e revisar o rascunho, **Confirmar compra e recebimento** registra o compromisso e o recebimento integral na data informada, em uma transação. Exige operar, confirmar e receber compras. Qualquer erro desfaz ambas as etapas. Não gera pagamento; confirmação sem recebimento continua disponível.

## Conferência sem caixas obrigatórias — 20/11/2026
As declarações de destinatário e conferência contábil foram removidas por decisão do usuário (ADR 0062). Importar e confirmar são ações explícitas; não exigem marcar checkboxes em cada nota. Campos históricos de revisão são preservados, sem simular conferência da contabilidade. As validações fiscais e financeiras existentes continuam ativas. A tela de importação adapta seus campos e itens à largura do popup.

### Competência de materiais de consumo

Na conferência da NF do Bling, escolha **Somente financeiro — sem estoque** para visualizar a categoria e a competência do item. O campo inicia com a data da nota e permite escolher o período de consumo antes de importar o rascunho. No rascunho manual, preencha a competência do item sem estoque caso o consumo ocorra em outro período. Em branco, vale a data da compra, inclusive para as notas anteriores à atualização. Após confirmação ou recebimento, o administrador pode abrir **Corrigir categoria e competência** pela compra ou por Despesas. A correção exige motivo, registra o histórico e passa a valer na DRE e nas consultas por categoria. A NF, seus vencimentos, seus pagamentos e os movimentos de estoque conservam os dados originais.

## Preço fiscal de entrada

O valor unitário da NF-e de compra admite até dez casas decimais. O sistema arredonda o preço gerencial para seis casas com Decimal e ROUND_HALF_UP. O bruto da linha usa a quantidade multiplicada pelo preço fiscal original, com arredondamento em centavos. Se houver perda de precisão, a conferência mostra o original, o bruto e a diferença entre o bruto fiscal e o calculado pelo preço gerencial. A origem aprovada e os componentes do item conservam esses valores. Na edição do rascunho, mantenha a quantidade e o unitário dessas linhas.

Por exemplo, 100.000 unidades a 1,2345675000 resultam em R$ 123.456,75. O unitário gerencial de 1,234568 daria R$ 123.456,80. A diferença registrada de −R$ 0,05 não gera desconto, ajuste bancário ou despesa. Descontos, impostos e demais custos seguem a composição fiscal. Divergência no total da nota ou nas parcelas bloqueia o rascunho. Vendas e outros campos monetários mantêm seus limites.
