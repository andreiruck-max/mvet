## Uso e consumo na Agro

Na NF-e de compra externa normal, selecione **Destino do item** em cada linha. Deixe **Estoque** para mercadorias e escolha uma categoria da Agro para despesas. A data de competência começa na emissão da nota. Ajuste antes de criar o rascunho. Para uso e consumo não é necessário vincular um SKU. É preciso ter permissão para despesas e categorias ativas no plano da Agro.

Confira os totais separados antes de confirmar. A compra gera as parcelas do fornecedor uma única vez. Uma nota sem mercadorias dispensa recebimento de estoque. Em nota mista, apenas as mercadorias recebem frete externo e entram no depósito. Consulte a ADR 0113.

## Bonificação de fornecedor externo da Agro

Na conferência da NF-e, verifique a finalidade, o fornecedor e a ausência de cobrança. Para itens com CFOP terminado em 910, marque a confirmação da bonificação, escolha o depósito e crie o rascunho. Confira os produtos, salve eventuais ajustes e escolha **Confirmar bonificação sem financeiro**. Registre a entrada somente quando a mercadoria chegar.

A nota conserva os valores fiscais. As parcelas exibidas pelo Bling não criam contas a pagar. O recebimento soma unidades sem aumentar o valor do estoque da Agro. Cobranças de transporte devem ser registradas separadamente. O cancelamento segue a validação de movimentos posteriores. Veja as ADRs 0025 e 0111.

## Receber a compra externa da Agro

Na fila de compras do Bling, abra a nota confirmada. Confira o depósito e todas as quantidades. Informe a data em que recebeu a mercadoria e clique em **Receber compra no estoque da Agro**. Confira o número do movimento na própria nota. A operação é integral. Em caso de entrega parcial ou diferença de quantidade, aguarde a regularização antes de registrar. Consulte a ADR 0108.

## Confirmar compra externa da Agro

Na conferência da NF, salve as alterações do rascunho. Confira a lista de parcelas salvas e clique em **Confirmar compra e gerar títulos**. A confirmação encerra a edição, sem recebimento de estoque. Confira os valores antes de confirmar. Consulte a ADR 0107.

## Cancelar compra externa confirmada da Agro

Na empresa MVet Agro, abra a NF-e na fila de compras do Bling. Expanda **Cancelar compra da Agro**, confira o fornecedor, o valor e o depósito, informe o motivo e clique em **Confirmar cancelamento da compra**. A operação é integral e definitiva. O usuário precisa de permissão para operar e cancelar compras.

Estorne previamente qualquer pagamento, mesmo parcial. Após o recebimento, confira se houve outros movimentos dos produtos na Agro. Se houver, revise a sequência com o responsável pelo estoque. A nota permanece vinculada e não será importada novamente. Cancelar a compra no MVet não cancela a NF-e no Bling ou na Sefaz. Consulte a ADR 0110.

## Cancelamento da compra

Uma parcela cancelada individualmente permanece intacta quando a compra da Mercadovet é cancelada. Somente as parcelas pendentes dessa compra são canceladas. Uma obrigação fiscal em aberto requer revisão prévia.

## Rascunho de compra pelo Bling na Agro

Antes de salvar, confira o SKU local de cada linha. Para itens sem correspondência, selecione um produto da mesma unidade. O sistema preserva o código original do fornecedor e não converte embalagens. Consulte a ADR 0109.

O rascunho fica acessível pela conferência da nota. As parcelas são previsões do documento, sem títulos ou pagamentos. A importação utiliza a composição da NF e preserva os preços originais. É possível ajustar o depósito, a conta prevista da Agro, as observações, o frete externo e os vencimentos e valores das parcelas. O frete da transportadora compõe o custo de aquisição. As parcelas devem fechar o valor da NF. A edição conserva as linhas fiscais aprovadas e exige a revisão atual da nota e do rascunho. Para notas entre empresas, use o fluxo de regularização correspondente. Consulte a ADR 0106.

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

**MVet 3.0 — propriedade da compra.** Rascunho, itens, recebimento, estorno e
parcelas preservam a empresa compradora, também na importação do Bling.
Títulos herdam o CNPJ da parcela. A conta prevista pertence ao mesmo CNPJ e
não gera movimentação bancária. O PostgreSQL verifica esses vínculos (ADR 0092).

O número/série do fornecedor e a chave de reenvio são exclusivos por CNPJ
comprador. Acesso individual ao detalhe, inclusive por URL direta, seleciona a
empresa no servidor. O banco 3.0 admite rascunho secundário manual isolado
para homologação; a operação da Agro permanece bloqueada (ADR 0093).

Se os produtos já chegaram, **Confirmar compra e recebimento** no rascunho
(registrado à mão ou importado do Bling) permite informar a data real. O botão
exige as permissões de confirmar e receber. Estoque e títulos são gravados
na mesma transação: uma data inválida não deixa parcelas penduradas. A opção
**Confirmar compra** continua disponível para mercadoria em trânsito. Um duplo
clique não duplica o recebimento. Pagamento bancário é uma ação separada.

Uma NF-e de entrada emitida por terceiro identifica esse terceiro como comprador. Mesmo que o CNPJ da conexão apareça em destinatário, a fila bloqueia a importação.

Na conferência do Bling, uma NF-e com compradora divergente no XML fica bloqueada.
O aviso permanece mesmo se uma consulta posterior não trouxer o XML. A ação
**Atualizar dados do Bling** permite verificar a identificação novamente.
Uma divergência descoberta depois não desfaz uma entrada ou um título já
registrado, mas impede os passos ainda não realizados (ADR 0094).

**Custo na compra por SKU (3.0).** Em cada linha, abra **Impostos e créditos
deste produto**. IPI, ST/FCP-ST e II/IPI devolvido incluídos na nota compõem
a obrigação com o fornecedor; ST e DIFAL de entrada pagos separadamente não a
aumentam. Créditos recuperáveis informados são deduzidos do custo da linha.
Frete da transportadora fora da NF continua rateado apenas sobre itens de
estoque. O recebimento usa o total exato da linha; o custo unitário mostrado
tem seis casas e não é multiplicado novamente para lançar o estoque.

Para apropriar crédito recuperável, o master informa a referência da regra da contabilidade no cadastro da empresa compradora. Em cada item com crédito, registre o valor e a referência do documento ou apuração que o comprova. A confirmação verifica novamente a regra e registra a orientação vigente na auditoria. O crédito reduz o custo daquela linha. As parcelas do fornecedor e o valor bruto dos tributos externos continuam integrais. Ver [ADR 0096](adr/0096-creditos-comprovados-na-compra.md).

Na conferência de NF-e do Bling, o XML da mesma chave pode preencher NCM,
CFOP, descontos e tributos incluídos de cada linha. Informe o ST e o DIFAL
externos por NCM (uma linha `NCM=valor`). **Calcular prévia dos custos** compara
fornecedor, tributos externos e aquisição após créditos e mostra o custo por
SKU; não cria rascunho, produtos, títulos ou entrada. O rateio usa só as linhas
do NCM indicado, por valor líquido do item e maiores restos em centavos. Veja
[ADR 0095](adr/0095-purchase-invoice-cost-per-item.md).

Após confirmar a compra, quem pode criar títulos no Financeiro encontra
**Tributos externos da compra → Registrar obrigação fiscal**. Informe ST ou
DIFAL, o credor e o vencimento; a conta prevista é opcional e deve pertencer
à compradora. Uma nota gera no máximo um título de cada tributo. A obrigação
vai ao financeiro pelo valor bruto recolhido, sem alterar parcelas, estoque ou
DRE e sem efetuar pagamento. Se a compra precisar ser cancelada, confira os
títulos fiscais antes; o sistema não os cancela por conta própria.

### Nota de fornecedora do grupo

No detalhe da compra, **Fornecimento entre empresas** indica que a NF contém
estoque fornecido por outro CNPJ do grupo. Confira a empresa, o depósito e os
itens. O rascunho pode ser editado ou cancelado. A confirmação comum fica
bloqueada inclusive para notas mistas. Uma compra em trânsito que passe a
apresentar esse vínculo conserva o título existente para conciliação.
A entrada exclusiva de serviços ou uso mantém seu tratamento normal.
[ADR 0101](adr/0101-recebimento-de-fornecedora-do-grupo.md)

Na venda, o operador pode conferir a linha da nota de fornecimento pendente
pela chave da NF-e da compradora. O valor usado para o CMV vem do custo de
aquisição da linha, inclusive na conferência parcial. A nota permanece
em rascunho durante a prévia. Consulte [o fluxo de vendas](SALES.md).

Na entrada de emissão própria, uma reconsulta sem XML conserva a identificação anterior. Se o XML relido trouxer uma contraparte sem CNPJ, a conferência de fornecimento fica indisponível até a divergência ser esclarecida.

### Entrada documental da Mercadovet na Agro (laboratório 3.0)

Selecione a Agro ativa no contexto empresarial e abra **Importar NF-e da Mercadovet**. O usuário precisa de permissão para operar compras na Agro. Envie um XML processado de NF-e modelo 55, de saída normal, com a Mercadovet identificada como emitente e a Agro como destinatária. A página exibe a chave, o ambiente informado, o protocolo, os produtos, os preços e as duplicatas.

A conferência utiliza o conteúdo do arquivo enviado. Não consulta a situação atual da nota na SEFAZ nem verifica assinatura digital. Um registro por chave conserva a projeção fiscal original, com auditoria. Um reenvio com alteração nos dados conferidos é rejeitado. O recebimento documental não confirma uma compra, não transfere propriedade e não gera obrigação financeira.

A importação da Agro vincula cada posição do XML ao produto simples e ativo de SKU igual e unidade compatível. A comparação de unidade ignora caixa e espaços nas extremidades. Duas linhas com o mesmo SKU mantêm vínculos separados, identificados por seu número no XML. A tela mostra o nome registrado na conferência e o identificador do produto.

Linhas sem correspondência ficam pendentes. Após conferir o cadastro, use **Rever produtos pendentes** na própria nota. A ação atende também notas importadas anteriormente e preserva vínculos já registrados. A criação dos vínculos mantém estoques, custos e títulos intactos.

A conferência das duplicatas da Agro compara a soma ao total da NF e mostra diferenças em reais, números repetidos e vencimentos anteriores à emissão. A tela também identifica XML sem duplicatas.

No laboratório, o master pode selecionar um depósito físico e transferir à Agro os produtos de uma NF integralmente vinculada. A saída usa o custo médio local da Mercadovet. A Agro recebe o custo documentado nas linhas, inclusive os acréscimos e descontos da própria NF. A data do movimento é o dia da confirmação. As duas operações são atômicas e o reenvio não as duplica. O estorno exige motivo, reverte os dois livros e encerra a transferência da chave. Saldo negativo da Agro exige tratamento da venda de origem. O lançamento das duplicatas permanece separado.

Após transferir a propriedade, o master pode selecionar **Lançar parcelas a pagar na Agro** na própria NF. A ação exige duplicatas conferidas e cria um título patrimonial da compradora por posição no XML. O reenvio preserva os títulos. Estornar o estoque conserva a obrigação documental; o cancelamento das parcelas é separado e exige motivo. Parcelas canceladas conservam seu vínculo para impedir relançamento. A baixa pelo banco próprio permanece pendente.

## Preço fiscal de entrada

O valor unitário da NF-e de compra admite até dez casas decimais. O sistema arredonda o preço gerencial para seis casas com Decimal e ROUND_HALF_UP. O bruto da linha usa a quantidade multiplicada pelo preço fiscal original, com arredondamento em centavos. Se houver perda de precisão, a conferência mostra o original, o bruto e a diferença entre o bruto fiscal e o calculado pelo preço gerencial. A origem aprovada e os componentes do item conservam esses valores. Na edição do rascunho, mantenha a quantidade e o unitário dessas linhas.

Por exemplo, 100.000 unidades a 1,2345675000 resultam em R$ 123.456,75. O unitário gerencial de 1,234568 daria R$ 123.456,80. A diferença registrada de −R$ 0,05 não gera desconto, ajuste bancário ou despesa. Descontos, impostos e demais custos seguem a composição fiscal. Divergência no total da nota ou nas parcelas bloqueia o rascunho. Vendas e outros campos monetários mantêm seus limites.

### NF de fornecimento com saldo negativo da Agro

O administrador confere a cobertura por venda antes de transferir a nota inteira. As linhas repetidas de um produto são somadas. O saldo positivo remanescente fica no estoque a custo fiscal. As diferenças de custo das quantidades cobertas são apropriadas nas vendas originais. A nota mantém os vínculos para consulta após estorno. Consulte a ADR 0122.

## Faltas da Agro

Na Agro, o master pode filtrar por depósito, SKU ou nome, abrir as vendas de origem e conferir o saldo da Mercadovet no mesmo local. O sistema limita a proposta ao saldo disponível, avisa sobre XML importado ainda sem transferência e exclui da sugestão itens inativos ou sem rastreabilidade suficiente. Conferir esses documentos antes de emitir outra nota.

Para simular o preço, selecionar a regra vigente da Mercadovet. Conferir os totais por linha e o resíduo de arredondamento. A consulta não emite NF, reserva estoque ou cria títulos. A transferência exige conferência separada com os valores reais da nota.

Após a transferência, conferir na fornecedora o imposto da nota conforme a ADR 0125. Estornar o estoque não cancela a NF no Bling nem liquida duplicatas. A posição do grupo exibe a diferença interna remanescente e o valor sem essa diferença para quem pode consultar os custos dos dois CNPJs.

## Compras manuais na Agro

Em Compras → Compras da Agro, use Nova compra manual para compras externas.
Selecione o fornecedor, o depósito e os itens. Para consumo, escolha a
categoria da Agro. Sem competência preenchida vale a data da compra.
Confira frete, descontos, tributos e parcelas antes de confirmar.

Confirmar compra registra a obrigação. Receber registra a entrada física.
Confirmar e receber executa as duas ações juntas. Notas só de consumo
dispensam recebimento. A baixa parcial exige conta da Agro. Para cancelar
após uma baixa, estorne o pagamento primeiro e informe o motivo.

Os filtros da lista também definem os arquivos PDF e Excel. O relatório
mostra uma linha por parcela e inclui compras sem parcelas. Notas do Bling
continuam no fluxo próprio de conferência. Para ST e DIFAL externos, abra a compra confirmada e escolha Registrar título fiscal.
Selecione o tributo, informe credor e vencimento e confira a conta prevista.
O sistema calcula o valor pelos itens, sem alterar o total devido ao fornecedor.
Pagar é uma ação separada. Para cancelar a compra, estorne as baixas e cancele
cada título fiscal aberto. Um cancelamento não libera nova emissão do mesmo
tributo na mesma compra.

## Etapa 5 — Conferência da Agro

Na compra manual ou na conferência de entrada Bling, informe ST e DIFAL
externos por NCM quando disponíveis. Confira os valores por item no rascunho.
Para zerar um rateio existente, informe zero para o NCM. Deixar o campo
em branco mantém os valores individuais. Confira a classificação e a
competência do consumo em Despesas e o efeito no mês correspondente da DRE.

Na ficha do fornecedor, salve condições comerciais nas observações da Agro.
A lista de SKUs e a cotação dependem de acesso ao planejamento e da última
compra comercial recebida pela própria empresa. Ver ADR 0190.
