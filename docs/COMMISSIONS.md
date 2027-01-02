## Demonstrativos por empresa · ADR 0137

Na apuração mensal da Mercadovet ou no fechamento do parceiro da Agro, escolha a competência e o modelo de pagamento, completo ou auditoria. Selecione os detalhes e exporte PDF ou Excel. Use pagamento para envio ao parceiro. A memória é para controle interno. Em Comissões do grupo, confira créditos e débitos separadamente.

MVet Agro — Abra Fechamento mensal na ficha do parceiro para consultar o saldo de abertura, alterações por venda, pagamentos líquidos e saldo final. O mês corrente é uma prévia. Meses encerrados admitem fechamento permanente. Ao registrar pagamento, selecione uma conta para debitar o extrato de hoje ou mantenha o registro sem movimento bancário se a saída já foi contabilizada. O estorno segue a escolha original. ADR 0130.

MVet Agro — Devolução parcial recalcula a comissão pela regra original e ajusta a liberação ao principal líquido. Pagamentos anteriores permanecem no extrato. O excesso é compensado no saldo do parceiro. ADR 0129.

## MVet Agro — comissão por canal

1. Selecione a Agro e abra Comissões. Em Regras por canal, escolha Configurar. Informe o comissionado, a base e o percentual. Para reunir mais de um canal no mesmo saldo, selecione o mesmo nome cadastrado.
2. Confirme uma venda manual ou pelo Bling. A regra em vigor fica vinculada à venda. Um canal sem regra ativa continua sem comissão.
3. Em Contas a receber, registre o título e efetue a baixa quando receber. A liberação acompanha o principal efetivo. Baixas futuras aguardam a data indicada.
4. Abra o comissionado para conferir valor original, ajuste, comissão atual e parcela liberada. Em Revisões, confira as mudanças por imposto ou custo. O valor a pagar considera os pagamentos já feitos.
5. Registre o pagamento já realizado com sua referência. Essa ação não movimenta o banco. Para desfazer, use Estornar registro e informe o motivo.

Exemplo de compensação. Uma venda gerou R$ 7,00 de comissão. Com metade da venda recebida, foram pagos R$ 3,50. Após revisar o imposto e o CMV, a comissão total caiu para R$ 6,40. A metade recebida passou a liberar R$ 3,20. O saldo ficou em −R$ 0,30. Quando entrou o restante da venda, ficaram disponíveis R$ 2,90.

A posição da Agro é acumulada. As seções seguintes descrevem o fluxo da Mercadovet.

## Ajustes de períodos anteriores

Em Comissões → Apuração mensal, escolha o parceiro e o mês do ajuste. A seção agrupa as parcelas de cada correção em uma linha. A comissão anterior e a nova representam a venda inteira. A diferença liberada acompanha apenas o recebimento. O saldo da venda após o ajuste considera os pagamentos alocados até aquele evento. A alíquota e a diferença de imposto exigem acesso a custos e margens. Em revisões antigas, os dados fiscais aparecem quando o comando identifica a revisão tributária.

Exemplo com comissão paga de R$ 43,88 e comissão revista de R$ 41,50. O débito é R$ 2,38. Uma liberação de R$ 1,00 deixa R$ 1,38 para o mês seguinte. Com mais R$ 5,00 liberados, o máximo a pagar é R$ 3,62.

O fechamento parte do crédito anterior menos a dívida anterior, soma liberações e ajustes com sinal e deduz pagamentos líquidos de estornos. Compensações realizadas indicam quanto foi absorvido pelos créditos. Subtraí-las novamente duplicaria o desconto. Os filtros de vendas e parcelas preservam esse fechamento integral.

### Título consolidado

Em Apuração mensal → Vincular título existente, o administrador seleciona um título manual a pagar de “Comissões já apropriadas”. Confira o favorecido, o saldo líquido **atual** de todas as competências e os pagamentos anteriores. Use somente um título que represente o saldo integral do parceiro. O vínculo é permanente e exige motivo. Títulos já encerrados ficam no histórico. A primeira vinculação de títulos antigos exige conferência humana porque a classificação financeira original não identifica o parceiro.

Enquanto houver saldo vinculado, registre a baixa no Financeiro, na data efetiva, pelo principal líquido. O operador precisa das permissões financeiras e de gestão de comissões. O estorno dessa baixa também começa pelo Financeiro. Baixas anteriores ao vínculo permanecem sob conferência manual no livro. O sistema não cria título substituto ao encerrar uma obrigação. Sem título pendente vinculado, use o registro de pagamento em Comissões.

13/11/2026 — Parceiro comercial (% do lucro): nova opção de tipo. Base = receita (produtos − descontos + ajuste) + frete recebido − frete pago − taxas − deduções (outros custos, custos adicionais e DIFAL) − imposto − CMV efetivo. A própria comissão não reduz sua base. Base negativa gera comissão percentual zero; valor manual explícito continua prioritário. Total dividido igualmente pelo número de parcelas, com conservação dos centavos. O recebimento parcial libera proporcionalmente à parcela.

Planos antigos preservam base produtos. Para converter um parceiro existente, editar seu tipo; a alteração recalcula os seus planos com auditoria. Alterar apenas percentual padrão continua valendo para novas definições. Alterações da alíquota efetiva recalculam planos de lucro das vendas confirmadas no período (inclusive hoje), preservando impostos manuais. Diferenças liberadas geram entradas positivas/negativas identificadas pelo período; pagamentos e alocações permanecem imutáveis. Cancelamento/devolução integral confirmado no MVet gera compensação das liberações. Cancelamentos externos no Bling continuam exigindo conferência local; não é criada propagação automática. Não há novo fluxo de devolução parcial nesta mudança.

06/11/2026 — Parcelas na nova venda para controle de comissão (vencimento e valor), com preservação dos vencimentos recebidos do Bling. Não gera recebíveis ou recebimentos. Descrição de transferência explicitamente opcional; revisão de parcelas aceita observação vazia e preserva auditoria. ADR 0053.

Atualização 02/11/2026: venda manual inclui cliente, comissionado opcional e comissão manual (vazio usa padrão; zero é explícito). Canal pode definir comissionado automático; confirmação cria controle com cliente e custo conciliado, sem liberar recebimento/pagamento. Bling conserva o cliente da nota. Migração vincula os canais CESAR/LUCAS aos comissionados solicitados quando os cadastros ativos forem únicos. ADR 0051.

Atualização 31/10/2026: PDFs com linhas e títulos compactos, cabeçalhos repetidos e seções que aproveitam a página disponível. Comissões preservam todos os termos e valores, com critérios no final e aviso simples quando não há pagamentos. Títulos acompanham o início da tabela sem empurrar todo o detalhamento para outra página. Vendas por canal, blocos de colunas, estoque por local e grupos de três dias do caixa não abrem páginas obrigatórias. Cada comissionado continua iniciando uma página própria. Sem mudança de cálculos, permissões ou dados do Excel.

Atualização 20/10/2026: Apuração mensal de comissões exporta PDF por vendedor e Excel com abas de resumo, liberações/ajustes e pagamentos do mês. Respeita mês e comissionado; funcionário exporta apenas a própria pessoa vinculada. Usa bases/percentuais históricos dos eventos, saldos até o corte e pagamentos/estornos. Explica a diferença entre pago no mês e pago da apuração; não inclui custos, margens ou bancos.

# Controle de comissões

## Operação
1. Em Comissões → Comissionados e percentuais, cadastre a pessoa. Usuário é opcional: representantes/parceiros não precisam de login. Percentual manual da venda tem prioridade sobre o da pessoa e o global; zero é um percentual válido. Alterar padrões não recalcula vendas anteriores.
2. Abra uma venda confirmada → Controle de comissão, ou Definir comissão de venda. Informe pessoa, cliente e cronograma. Parcelas iguais podem ser geradas por quantidade, primeiro vencimento e intervalo; para valores diferentes informe uma linha DD/MM/AAAA;valor. As parcelas devem reconciliar produtos − desconto + frete recebido. Ajuste gerencial de receita não integra essa base contratual.
3. Base elegível = produtos − descontos. Frete nunca integra comissão. Rateio proporcional aos valores das parcelas, com arredondamento acumulado que conserva centavos. A comissão prevista substitui o campo comissão da venda, com SaleCorrection; não cria segunda despesa na DRE. Somente vendas selecionadas para controle recebem comissionado; vendas sem comissionamento continuam válidas.
4. Registrar recebimento em cada parcela libera valor proporcional. Pode antecipar parcela futura informando recebimento efetivo hoje. Pagamento ainda não realizado não deve ser registrado. Data de novo evento não pode preceder o último evento da parcela.
5. Apuração mensal usa data da liberação e ajustes na data efetiva. Exibe pagamento por data e, separadamente, valores alocados às liberações do mês. Saldo anterior inclui liberações anteriores menos pagamentos alocados até o encerramento. Histórico de competências usa termos gravados em cada evento.
6. Registrar pagamento permite parcial e aloca automaticamente às liberações mais antigas, até o mês escolhido e nunca posteriores ao pagamento. A posição atual e a posição da data limitam o pagamento; compensações negativas reduzem o disponível. Pagamentos/estornos preservam alocações por evento, venda e parcela.

## Relação com financeiro
ADR 0022 permanece: novas vendas não geram recebíveis. Recebimentos neste módulo são comprovação manual para apuração, sem criar título ou crédito bancário; não são sincronizados com recebíveis históricos. Pagamento de comissão é registro da quitação realizada fora do módulo: não cria débito bancário nem outra despesa. Caso controle caixa no MVet, o débito deve ser lançado/conciliado uma única vez no financeiro, sem cadastrar despesa por competência adicional à comissão já incluída na venda. Integração bancária automática é evolução futura, não comportamento implícito.

## Correções e estornos
- Ajustar comissão altera percentual/total manual, com motivo, ator, antes/depois e revisão. Diferença já liberada é lançada hoje, preservando eventos antigos; custo da venda/DRE é corrigido pelo mecanismo auditado existente.
- Correção de produtos/desconto na venda recalcula base e comissão; cronograma/recebimentos mantêm valores contratados e pesos originais. Divergência com valor atual aparece na ficha. Revisar parcelas permite conciliar valores/vencimentos, preservando cada parcela e impedindo reduzir seu valor abaixo do recebido. Diferenças de liberação são registradas hoje. Uma correção de comissão controlada deve usar o módulo, e não editar comissão isoladamente na venda.
- Cancelar venda zera liberação por contrapartidas; recebimentos e pagamentos permanecem. Recuperar venda restaura liberação correspondente aos recebimentos líquidos. Comissão paga passa a saldo negativo até recuperação ou compensação.
- Estornar recebimento reduz recebido e liberação proporcional pelo percentual vigente. Estorno de pagamento registra valor e alocações negativos e reabre saldo. Não há exclusão ou alteração direta do livro.
- Saldo negativo de uma venda compensa saldo positivo de outras vendas da mesma pessoa; não transfere dívida entre pessoas. Detalhamento pode mostrar positivos e negativos que se anulam no resumo.

## Acessos e integridade
`core.view_own_commissions`: somente pessoa vinculada ao próprio usuário, inclusive fichas, apuração e pagamentos; sem escrita.
`core.manage_commissions`: gestão integral de comissões, inclusive pagamentos e correções; não concede bancos, CMV ou DRE. Master já possui acesso. Backend valida todas as ações; nenhuma permissão depende de nome de grupo.
Comissionado com histórico não pode trocar usuário já vinculado. Pode inativar sem excluir histórico; inativação impede novos planos, mas preserva recebimentos/pagamentos pendentes. Valores usam Decimal. Mutex de domínio e transações evitam pagamentos concorrentes; UUID/fingerprint impede reenvio divergente. Triggers PostgreSQL tornam comandos, liberações, pagamentos e alocações imutáveis. Sem editor transacional no admin.

## Validação
Cenários automatizados: frete/desconto; rateio desigual e centavos; recebimento parcial; idempotência; limite de pagamento; compensação; cancelamento/recuperação; ajustes; snapshot; mudança de base; corte mensal; escopo de usuário; concorrência PostgreSQL e proteção do livro. Browser: criar plano, receber parcela, pagar parcialmente, apurar e consultar como funcionário no celular.

## Filtros rápidos
Controle e conferência de comissões oferecem períodos prontos para as datas de venda: hoje, ontem, últimos 7 dias, semana atual (segunda a domingo), semana passada, mês atual, mês passado e ano atual. Usam a data local do MVet. Selecionar aplica automaticamente e mantém os demais critérios. Editar uma data muda para personalizado. Datas de recebimento permanecem independentes.


### Valor manual na definição de comissão (22/10/2026)

A tela Definir comissão da venda aceita valor total manual em R$, opcional. Preenchido, prevalece sobre o percentual; vazio mantém a prioridade percentual manual, padrão do comissionado e padrão global. Zero é valor explícito. O total manual é auditado, rateado nas parcelas e substitui a comissão da venda sem duplicar custo. Funciona também sem percentual configurado.

## Transição MVet 3.0
Comissionados e percentuais padrão têm empresa proprietária (ADR 0075). Criação de
plano valida a empresa da pessoa e busca padrão da empresa da venda. Segunda empresa
ainda bloqueada até contextualização completa dos fluxos.

## Apuração líquida mensal

Em Comissões → Apuração mensal, selecione a competência e o comissionado. O padrão Somente pendentes destaca o saldo ainda disponível e os débitos em aberto. A compensação indica qual crédito cobriu qual débito. Consulte Pagas, Estornadas, Compensadas ou Todas para examinar o histórico. Futuras depende dos recebimentos do cliente e da previsão vigente do contrato. Os filtros detalham o fechamento, sem reduzir os totais do mês. No PDF e no Excel use as posições para conferir o saldo. Os eventos de auditoria e os relatórios de vendas não devem ser somados às posições.

O saldo de abertura inclui créditos quitados durante o mês. O pendente de períodos anteriores mostra quanto restou deles no corte. Por exemplo, com 100 de abertura, pagamento de 100 e nova liberação de 8, restam zero de períodos anteriores e 8 a pagar. Uma correção negativa de 10 deixaria 2 a transportar. Compensações já integram o cálculo e são informativas. O recebimento do cliente libera comissão e o pagamento ao comissionado consome o crédito.

O administrador pode usar **Conferir histórico de comissões sobre lucro** após aplicar o filtro de comissionado. A ação verifica todas as competências dos planos ativos de vendas confirmadas sobre lucro. Compara base, comissão da venda, plano, previsão e liberação proporcional por parcela, respeitando valores fixados. Registra commission_history_check por plano e lista diferenças para investigação. Não lança correções nem identifica vendas sem plano. Para dados antigos, consulte a revisão fiscal vinculada quando os impostos não estiverem disponíveis no evento. A rotina não estima valores históricos ausentes.

A conferência está limitada ao contexto autorizado da empresa principal durante a transição.

## Comissão automática nas próximas vendas

1. Em Comissões → Comissionados e percentuais, confira o tipo Parceiro comercial (% do lucro), o percentual e os canais ativos. Configure o vínculo em Canais de venda. Sem percentual individual vale o padrão global. Confira qualquer aviso de percentual zero ou ausente.
2. Em Nova venda ou Conferir venda do Bling, escolha o canal correto. A pessoa explícita tem prioridade. Confira o nome indicado e mantenha desmarcada a opção de fixar comissão. O administrador vê o percentual. Sem vínculo ou pessoa, a venda fica sem plano.
3. Ao confirmar, o MVet deduz custos e impostos, calcula sobre o lucro antes da própria comissão e divide o valor pelas parcelas. A previsão não movimenta caixa. Registre os recebimentos reais para liberar os créditos. Correções posteriores recalculam a comissão percentual e ajustam o valor liberado. Registre separadamente a quitação do parceiro.
4. Para uma exceção, marque Fixar comissão desta venda em reais e informe o total, inclusive zero. O valor continua fixo em revisões fiscais. A conferência histórica na apuração identifica os planos manuais à parte. Não altere o tipo do cadastro para testar uma venda, pois isso pode recalcular contratos existentes.

## Cadastro e seleção na MVet Agro — ADR 0183

Em **Comissões → Novo comissionado e percentual geral**, informe o padrão da
Agro e salve. Cadastre nome, tipo, situação e, se necessário, um percentual
individual. Deixe o percentual vazio para adotar o geral. Zero individual
prevalece sobre o geral. Abra **Cadastro** na linha de um nome já existente.

Em **Regras por canal**, mantenha a regra específica ou escolha usar o
cadastro. Na venda manual ou na preparação da nota Bling, a escolha de outro
comissionado vale só para a venda atual. Se marcar a opção de fixar o valor,
preencha inclusive quando for zero. Para voltar ao cálculo automático,
desmarque e limpe o valor. Salve a preparação antes de confirmar no Bling.

Para uma venda parcelada, abra **Definir parcelas para comissão** e indique
datas e valores. Confira se a soma fecha com produtos menos descontos mais
frete recebido. As parcelas de comissão não lançam recebíveis.

Para permitir consulta individual, associe o funcionário ativo no cadastro e
conceda na Agro a permissão de consultar as próprias comissões. **Minhas
comissões** mostra somente as vendas e pagamentos dele. O filtro por período
altera a lista de vendas e preserva a posição acumulada.

### Revisar comissão já confirmada na Agro

Em **Comissões**, abra o comissionado e localize a venda. Em **Ajustar
comissão**, informe o percentual e o motivo. Para fixar um valor, use o
campo manual, inclusive para R$ 0,00. Para voltar ao cálculo automático,
limpe esse campo e confira o percentual. O ajuste vale somente para a venda.

Em **Reprogramar parcelas**, mantenha a quantidade, a ordem dos vencimentos
e a soma da venda com frete. Não desloque valores já recebidos ou reservados
para outra parcela. A agenda financeira permanece independente. Verifique o
saldo após salvar. Um pagamento superior à nova liberação aparece como saldo
a compensar no mesmo comissionado da Agro.

O administrador pode selecionar um comissionado ou todos em **Conferir
histórico**. A conferência dos planos sobre lucro separa fixos e automáticos
e aponta diferenças no custo e na liberação. Confira cada divergência antes
de ajustar o plano. A consulta registra o resultado e preserva os lançamentos.

### Vínculo financeiro na Agro

Como administrador, abra um parceiro sobre lucro e escolha **Vincular título
a pagar**. Confira o favorecido e as liquidações anteriores. Se houve baixa
antes do vínculo, confirme o registro correspondente no livro. Estornar
uma baixa anterior ao vínculo não estorna automaticamente um pagamento
manual sem referência comprovada. Confira os dois históricos.

Com saldo aberto, use **Conferir título vinculado**. Quando uma baixa futura
de venda se tornar efetiva apenas pela passagem da data, use **Atualizar saldo
do título** antes de pagar. A baixa desse título substitui o registro de
pagamento avulso. O Financeiro controla o estorno. A memória de auditoria
identifica livro, título, operação, data efetiva e valor.

### Demonstrativos da Agro

Em pagamento, confira primeiro o saldo do parceiro. O valor revisado por
parcela é a comissão dos recebimentos nas condições do corte. A baixa do
parceiro é global dentro da Agro. Desmarque o detalhe das parcelas para
agrupar por venda. O completo inclui previsões e pagamentos. A auditoria
inclui condições, revisões e vínculos financeiros. Consulte a ADR 0186.

### Conferência individual da Agro

Abra **Comissões → Conferência de comissões** ou **Minhas comissões**.
O resumo inclui toda a carteira autorizada. Os filtros afetam a lista de
vendas. Escolha o período, o estado da liberação, o recebimento da venda
ou a posição do parceiro. Para consultar uma baixa, informe as datas do
recebimento. A busca considera baixas efetivas até hoje, sem estornos.
A coluna liberada mostra o acumulado atual da venda, inclusive recebimentos
anteriores ao intervalo. A busca por cliente requer gestão e consulta de vendas.

Clique na venda para conferir a condição atual, o valor original, o que já
foi liberado e o cronograma vigente. Uma devolução reduz as parcelas finais.
O histórico de pagamentos e estornos usa a data de registro no livro.
Quando há vínculo financeiro, a gestão também vê a data da operação.
Clique no parceiro para abrir o registro correspondente. O funcionário
vê apenas os próprios registros, sem motivos internos ou contas bancárias.

### MVet Agro — definir comissão depois da confirmação

Acesse **Comissões → Definir comissão de venda** ou abra uma venda da Agro
confirmada e sem plano. Pesquise pelo número da venda ou da NF. Consultar
o cliente exige acesso às vendas. A escolha exige gestão de comissões na
Agro. O Grupo e a consulta pessoal continuam sem autorização para gravar.

Selecione um comissionado ativo, confira o valor atual, os vencimentos e
o motivo. Um valor fixo preenchido, inclusive zero, prevalece. Para usar
percentual, deixe o valor fixo em branco. O percentual manual tem prioridade
sobre o individual e o padrão da Agro. O nome informado identifica o cliente
no plano e no demonstrativo. O cadastro da venda permanece inalterado.

A comissão substitui o custo anterior na DRE da venda. A liberação ocorre
a partir do vínculo e considera o principal já efetivado. Se uma venda de
dezembro foi recebida em dezembro e vinculada em janeiro, a comissão
liberada entra em janeiro. O principal recebido em dezembro continua em
dezembro. Confira o resultado na memória de cálculo e no saldo do parceiro.

As parcelas do plano não criam um recebível. Quando houver título de comissão
em aberto vinculado ao parceiro, confira o novo saldo no Financeiro. Faça
a baixa pelo título. Para corrigir uma condição já registrada use o histórico
do plano. Nunca reconfirme a venda para atribuir a comissão.

## Apuração mensal da MVet Agro

Em Comissões, a posição atual mostra os valores acumulados. Em **Apuração
mensal**, escolha a competência, o comissionado e a situação. Crédito aumenta
o saldo e débito o reduz. O pago líquido desconta os estornos de pagamento.
Um valor negativo só compensa créditos do mesmo comissionado na Agro.

Abra **Variações por venda** para conferir o liberado antes e no corte.
**Fechamento e demonstrativos** abre a mesma competência do parceiro, com
pagamento, completo e memória de cálculo. A prévia do mês em curso continua
aberta. Gerar o resumo em PDF ou Excel inclui todos os resultados filtrados.
O limite é de 2.000 linhas em PDF ou 10.000 em Excel. Se necessário,
selecione um parceiro. Nenhuma linha é descartada para caber no arquivo.

Em **Minhas comissões**, a apuração pessoal usa o perfil ativo do usuário e
permite baixar apenas o seu resumo. Recebimentos e estornos financeiros
exigem as permissões próprias. Se houver título vinculado em aberto, efetue
a baixa pelo Financeiro e confira a conciliação antes de trocar a categoria.
