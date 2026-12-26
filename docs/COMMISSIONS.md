## Ajustes de períodos anteriores

Em Comissões → Apuração mensal, escolha o parceiro e o mês do ajuste. A seção agrupa as parcelas de cada correção em uma linha. A comissão anterior e a nova representam a venda inteira. A diferença liberada acompanha apenas o recebimento. O saldo da venda após o ajuste considera os pagamentos alocados até aquele evento. A alíquota e a diferença de imposto exigem acesso a custos e margens. Em revisões antigas, os dados fiscais aparecem quando o comando identifica a revisão tributária.

Exemplo com comissão paga de R$ 43,88 e comissão revista de R$ 41,50. O débito é R$ 2,38. Uma liberação de R$ 1,00 deixa R$ 1,38 para o mês seguinte. Com mais R$ 5,00 liberados, o máximo a pagar é R$ 3,62.

O fechamento parte do crédito anterior menos a dívida anterior, soma liberações e ajustes com sinal e deduz pagamentos líquidos de estornos. Compensações realizadas indicam quanto foi absorvido pelos créditos. Subtraí-las novamente duplicaria o desconto. Os filtros de vendas e parcelas preservam esse fechamento integral.

### Título consolidado

Em Apuração mensal → Vincular título existente, o administrador seleciona um título manual a pagar de “Comissões já apropriadas”. Confira o favorecido, o saldo líquido **atual** de todas as competências e os pagamentos anteriores. Use somente um título que represente o saldo integral do parceiro. O vínculo é permanente e exige motivo. Títulos já encerrados ficam no histórico. A primeira vinculação de títulos antigos exige conferência humana porque a classificação financeira original não identifica o parceiro.

Enquanto houver saldo vinculado, registre a baixa no Financeiro, na data efetiva, pelo principal líquido. O operador precisa das permissões financeiras e de gestão de comissões. O estorno dessa baixa também começa pelo Financeiro. Baixas anteriores ao vínculo permanecem sob conferência manual no livro. O sistema não cria título substituto ao encerrar uma obrigação. Sem título pendente vinculado, use o registro de pagamento em Comissões.

18/11/2026 — Comissões: valor da venda (produtos − desconto + frete recebido) exibido separadamente da base no controle, conferência e detalhe. Cálculos e valores das comissões preservados.

Vendas recebidas inclui vendas com recebimento líquido positivo em qualquer parcela no mês. A mesma venda pode ter saldo em Vendas a receber. O fechamento conta cada venda uma vez.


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

A composição da apuração mensal, o PDF e a aba **Liberações e ajustes** do Excel mostram **Valor da venda** e **Base da comissão** em colunas distintas. Produtos de R$ 1.000, desconto de R$ 100 e frete recebido de R$ 50 resultam em venda de R$ 950 e base de produtos de R$ 900. Para parceiro remunerado pelo lucro, a segunda coluna mantém o lucro aplicado ao evento. O total da venda é uma referência repetida nas parcelas, não um valor a somar por liberação. Novos eventos guardam esse total e os termos aplicados. Para eventos anteriores, a referência é o valor atual da venda e a base continua sendo a histórica do evento.

### Demonstrativos para todos os comissionados

Em **Comissões → Apuração mensal**, selecione a pessoa e a competência. O filtro de situação controla a consulta em tela. As novas opções de PDF e Excel sempre usam o fechamento inteiro do mês, inclusive ao consultar períodos passados. Para consultar todos os comissionados é preciso permissão de gestão. Custos, margens e revisões fiscais detalhadas exigem as permissões de custos e margens.

- **Demonstrativo para pagamento** abre com o fechamento. A tabela cronológica mostra os recebimentos do cliente, inclusive de vendas anteriores. Cada venda exibe seus valores econômicos uma vez. A comissão revisada inclui os ajustes da parcela no mês, apresentados na última data de recebimento daquela parcela. A coluna líquida usa os saldos dos eventos após pagamentos e compensações. A conferência mostra a parcela do saldo líquido que vem das demais linhas do livro.
- **Demonstrativo completo** acrescenta previsão por mês de vencimento e saldo de cada parcela aberta. Vencimento anterior ao corte indica atraso. O corte é o último dia do mês ou hoje, o que ocorrer antes. O saldo a receber não gera crédito disponível.
- **Memória de cálculo e auditoria** inclui o histórico individual do período, pagamentos, estornos, produtos e os ajustes de períodos anteriores ainda em aberto. Prefira Excel para filtrar os registros. As duas tabelas de revisões do PDF se relacionam pela coluna Ref.

Produtos e histórico são opcionais nos dois primeiros formatos. Desmarque o detalhamento para resumir por venda. Os endereços antigos sem modalidade ou com as antigas seções continuam disponíveis para integrações. A impressão em A4 paisagem identifica como parcial a competência ainda em andamento. O número de páginas acompanha o volume de dados.

Ajustes da mesma venda e regra tributária passam da primeira alíquota à última antes da consolidação por competência e motivo. O demonstrativo simplificado omite impactos líquidos nulos. Valores compensados explicam o uso dos créditos e não representam novo desconto. A exportação registra a consulta em auditoria e não grava eventos no livro.

**Custos** soma CMV efetivo, frete pago, taxas, outros custos e custos adicionais. **Impostos** reúne imposto da venda e DIFAL. A base da comissão é o lucro antes da própria comissão, com piso zero. Lucro e base são comparados em centavos antes da exibição. Em caso de prejuízo, o demonstrativo identifica o lucro negativo e a base aplicada. O valor comercial inclui frete recebido. Ajustes de receita continuam no cálculo do lucro. A composição econômica exige acesso a custos e margens.

O fechamento apresenta os seguintes valores por parceiro:

- **Total vendido no período** e **comissão total das vendas do período** somam cada venda ativa do mês uma vez, pelo valor comercial e pela comissão prevista vigente.
- **Recebido no período** soma os recebimentos de clientes registrados em Comissões, líquidos de estornos pela data do evento, inclusive de vendas anteriores.
- **A receber dos clientes** soma o saldo das parcelas das vendas ativas até a data de fechamento, incluindo vendas anteriores em aberto. O cálculo usa o cronograma vigente, que pode divergir do valor comercial após uma revisão.
- **Comissão liberada no período** soma as liberações líquidas pela data do evento, inclusive recebimentos parciais de vendas anteriores. Planos históricos de um parceiro preservam a base de produtos e os percentuais contratados na venda. A coluna **Liberada no mês** mostra a parte de cada parcela que compõe esse total.
- **Comissão liberada a receber** é o saldo das liberações até o fechamento, já descontados os pagamentos ao parceiro e consideradas as compensações anteriores.

Valores comerciais, custos, situação da venda e cronograma usam as condições na emissão. Recebimentos, liberações e pagamentos seguem a data efetiva. O saldo de clientes se refere aos planos de comissão do parceiro.

## Apuração líquida mensal

Em Comissões → Apuração mensal, selecione a competência e o comissionado. O padrão Somente pendentes destaca o saldo ainda disponível e os débitos em aberto. A compensação indica qual crédito cobriu qual débito. Consulte Pagas, Estornadas, Compensadas ou Todas para examinar o histórico. Futuras depende dos recebimentos do cliente e da previsão vigente do contrato. Os filtros detalham o fechamento, sem reduzir os totais do mês. No PDF e no Excel use as posições para conferir o saldo. Os eventos de auditoria e os relatórios de vendas não devem ser somados às posições.

O saldo de abertura inclui créditos quitados durante o mês. O pendente de períodos anteriores mostra quanto restou deles no corte. Por exemplo, com 100 de abertura, pagamento de 100 e nova liberação de 8, restam zero de períodos anteriores e 8 a pagar. Uma correção negativa de 10 deixaria 2 a transportar. Compensações já integram o cálculo e são informativas. O recebimento do cliente libera comissão e o pagamento ao comissionado consome o crédito.

O administrador pode usar **Conferir histórico de comissões sobre lucro** após aplicar o filtro de comissionado. A ação verifica todas as competências dos planos ativos de vendas confirmadas sobre lucro. Compara base, comissão da venda, plano, previsão e liberação proporcional por parcela, respeitando valores fixados. Registra commission_history_check por plano e lista diferenças para investigação. Não lança correções nem identifica vendas sem plano. Para dados antigos, consulte a revisão fiscal vinculada quando os impostos não estiverem disponíveis no evento. A rotina não estima valores históricos ausentes.

## Comissão automática nas próximas vendas

1. Em Comissões → Comissionados e percentuais, confira o tipo Parceiro comercial (% do lucro), o percentual e os canais ativos. Configure o vínculo em Canais de venda. Sem percentual individual vale o padrão global. Confira qualquer aviso de percentual zero ou ausente.
2. Em Nova venda ou Conferir venda do Bling, escolha o canal correto. A pessoa explícita tem prioridade. Confira o nome indicado e mantenha desmarcada a opção de fixar comissão. O administrador vê o percentual. Sem vínculo ou pessoa, a venda fica sem plano.
3. Ao confirmar, o MVet deduz custos e impostos, calcula sobre o lucro antes da própria comissão e divide o valor pelas parcelas. A previsão não movimenta caixa. Registre os recebimentos reais para liberar os créditos. Correções posteriores recalculam a comissão percentual e ajustam o valor liberado. Registre separadamente a quitação do parceiro.
4. Para uma exceção, marque Fixar comissão desta venda em reais e informe o total, inclusive zero. O valor continua fixo em revisões fiscais. A conferência histórica na apuração identifica os planos manuais à parte. Não altere o tipo do cadastro para testar uma venda, pois isso pode recalcular contratos existentes.
