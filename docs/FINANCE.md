Atualização 03/11/2026: fluxo de caixa abre em Somente realizado, inclusive ao limpar filtros ou consultar sem informar visão. Realizado + previsto continua disponível por seleção explícita. Exportações usam o mesmo padrão. Nenhuma alteração em lançamentos ou cálculos.

Atualização 02/11/2026: edição auditada de títulos pelo master (valor, descrição, favorecido, classificação, datas, conta e observação), com motivo e histórico antes/depois. Atalho Editar nas listas de despesas e títulos; obrigação de despesa encaminha ao editor da origem. Valores liquidados e livro bancário preservados. Parcelas de compras mostram obrigação atual e valor contratual original; relatório do fornecedor e exportação acompanham o valor atual. ADR 0050.

## Extrato bancário — mês e saldos (15/10/2026)

Ao abrir uma conta, o período padrão é o mês atual, inclusive com parâmetros de navegação. Lançamentos aparecem do mais recente ao mais antigo; saldo acumulado continua calculado cronologicamente. Abertura aparece ao final da última página. Cartões mostram saldo realizado hoje e saldo no último dia do filtro (previsto se futuro, realizado se passado).

## Fluxo de caixa — leitura dos pagamentos (15/10/2026)

Pagamentos pendentes e futuros ficam sempre expostos, sem acordeão. Removido o bloco Como ler os saldos. Vencimentos atrasados e de hoje recebem cor e rótulo textual; divisórias identificam mês e ano. Preservados filtros, paginação e regras financeiras.

## Antecipar parcelas — 09/10/2026
A ação Pagar / antecipar abre a liquidação da parcela, inclusive quando vence no futuro. Informe a data real do pagamento (hoje ou anterior, dentro das regras existentes). Liquidação parcial ou integral reduz a pendência e recalcula caixa realizado e projeção sem duplicação. Para um pagamento ainda não realizado, use Alterar previsão de vencimento / conta; não registrar como caixa realizado. Estorno recompõe a obrigação pelo serviço existente. Nenhuma mudança em regras de competência ou migrations nesta revisão.

# Financeiro — Fase 5
Atualização 09/10/2026: na página da conta, **Novo crédito** e **Novo débito** abrem o lançamento manual com entrada/saída previamente selecionada. O registro continua atômico, auditado e protegido contra duplicidade. Para pagamento de compra/despesa já existente, liquide seu título original em vez de duplicar a operação por lançamento manual.
Atualização 07/10/2026 (ADR 0027): Saldos e fluxo de caixa inicia com 15 dias (ontem a hoje + 13), sem paginação de dias. Quadro, cartões, API de caixa e exportação mostram somente contas ativas. Histórico de contas inativas permanece acessível pelo cadastro e página da conta; consultas consolidadas dos indicadores preservam todas as contas. A inativação não zera saldo, cancela obrigações nem altera o livro. Na página da conta: extrato cronológico com saldo acumulado, compromissos, edição, entrada/saída realizada e atalhos para previsão/transferência. Entrada/saída manual cria e liquida um título atomicamente com idempotência; não relançar títulos de compras ou despesas existentes. Classificação de caixa não substitui registro de despesa por competência.
Contas, títulos, liquidações, transferências e caixa diário implementados. Despesas por competência foram integradas na Fase 6; DRE permanece na Fase 7. Evidências de validação no PR de cada fase.

## Entidades
Compra é aquisição; parcela é obrigação. Recebimento físico cria estoque. Pagamento só ocorre por liquidação.
FinancialTitle unifica pagar/receber com vínculos para compra, venda ou despesa. Título legado tem flag de abertura e não gera nova competência.
FinancialAccount possui nome, instituição, tipo, saldo/data de abertura, status. Histórico impede exclusão física.
FinancialTransaction guarda conta, data, direção, valor, descrição, categoria, status, ator, origem e reversão.

## Pagamento/recebimento
Data efetiva, conta, valor pago e observação. Lock do título e unicidade da liquidação garantem idempotência. Política para juros/descontos/diferenças deve ser explícita; não zerar saldo pendente silenciosamente.
Cancelar título não é apagar pagamento. Liquidação realizada deve ser estornada antes de cancelar compromisso.

## Caixa
Quadro diário por conta: abertura + créditos − débitos = saldo final. Saldos derivados por consulta; lançamento passado afeta consultas posteriores.
Realizado: apenas valores efetivos até a data. Projetado: inclui compromissos/previstos, sem duplicar títulos liquidados.
Transferência própria cria duas pernas iguais; consolidado zero. Não entra na DRE.
Saldo inicial é abertura do dia. Empréstimo: principal patrimonial e juros financeiros separados.

## Despesas
Competência, vencimento, valor, favorecido, categoria hierárquica, status, conta/pagamento, recorrência. Regras determinísticas configuráveis por prioridade/campo/operador/valor/categoria; correção humana prevalece.
Testes: crédito/débito, transferência conservativa, saldo diário, retroativo, futuro, abertura, título legado, duplo clique e estorno.

## Operação implementada
1. Financeiro → Contas financeiras: cadastre instituição/tipo, saldo e data inicial. Saldo é o do início daquele dia; não relance operações já incluídas nele. Saldo negativo é aceito. Conta utilizada só pode ser inativada e sua abertura fica protegida. Conta nunca utilizada pode ser excluída com confirmação/auditoria.
2. Compras confirmadas geram um título a pagar por parcela, antes do recebimento físico. Vendas confirmadas geram recebível bruto (produtos − desconto + frete recebido). Não crie outro título para a mesma operação.
3. Abra título pela parcela ou por Contas a pagar e receber. Ajuste vencimento e conta prevista. Datas de liberação de marketplaces não são adivinhadas. Sem conta definida, a pendência aparece na projeção geral por vencimento.
4. Marcar como pago / Registrar recebimento solicita conta efetiva, data, principal baixado, juros, desconto, valor efetivo e observação. Pagamento parcial mantém o restante pendente. Reenvio não duplica débito/crédito.
5. Liquidação não é editada nem apagada: estorne com data/motivo e registre corretamente. Estorno reabre principal e preserva original/contraparte nas respectivas datas.

Valor efetivo = principal + juros/acréscimos − desconto/abatimento. Diferenças exigem observação. Abatimento integral pode encerrar principal sem movimento bancário, mantendo histórico. Retenção de marketplace pode ser abatimento identificado no recebível bruto; não altera margem da venda nem deve gerar outra taxa na DRE. Conciliação por tipo de retenção evoluirá nas próximas fases. Imposto da venda não gera pagamento automático.

## Manuais e abertura
Novo título registra crédito/débito previsto; liquidar registra o realizado. Datas futuras são apenas previstas. Data real respeita corte, origem e abertura da conta. Pendência anterior ao corte exige origem anterior a 15/09/2026 e flag de abertura; não gera nova competência. Principal de dívida e juros devem usar títulos/classificações distintos: patrimonial e financeiro.
Principal/origem do título são imutáveis: para corrigir valor, estorne liquidações, cancele e recrie. Vencimento, conta e observação podem mudar com auditoria/revisão otimista. Uma venda tem um título agregado com pagamentos parciais e previsão do saldo restante; cronograma com parcelas de venda em vencimentos distintos é evolução posterior.

## Previsões e consultas
Fluxo limitado a 62 dias por consulta. Realizado inclui original e estorno com efeito nas próprias datas; datas futuras mantêm o realizado atual. Projetado soma realizado, principal restante dos títulos e transferências previstas, sem duplicação. Títulos/previsões vencidos são carregados para hoje; o passado não recebe pendências atuais fictícias. Na visão geral, títulos sem conta compõem uma linha própria na projeção diária. Contas inativas preservam histórico e previsões, mas não recebem novas liquidações.
Transferência prevista pode ser realizada na data efetiva ou cancelada. Alterar valor/contas exige cancelar e refazer. Transferência realizada exige estorno integral. Não confundir transferência financeira com transferência física Mercadovet ↔ Full.

## Integração e proteção
Migração cria títulos de compras/vendas já confirmadas, sem gerar dinheiro. Cancelar origem exige primeiro estornar liquidações ativas. PurchaseInstallment preserva valor/vencimento contratual; situação/pagamentos derivam do título. Relatório do fornecedor soma somente o principal restante.
`operate_finance` permite operar sem conceder saldos consolidados. `view_finance` permite caixa/contas/API. Administração de contas exige ambas. Usuário de vendas não ganha acesso financeiro pelos vínculos automáticos. Não há admin transacional.
Lock compartilhado, UUID/fingerprint normalizado, revisão otimista, constraints e triggers protegem histórico e transferências equilibradas. Categorias básicas do caixa não substituem plano de contas/competência. Ver ADR 0011, testes e guias de implantação/backup.
# Integração com despesas (Fase 6)
Expense cria um FinancialTitle a pagar com source=expense, sem débito bancário. Liquidação e estorno usam o livro existente. Cancelar pelo módulo de despesas exige pagamentos estornados e cancela também a obrigação; cancelamento direto do título é bloqueado. Competência e plano histórico pertencem à despesa, não ao título nem à data do pagamento. Recorrência cria obrigações futuras sem caixa. Ver docs/EXPENSES.md.

## Atualização de 25/09/2026 — ADR 0022
Novas vendas não geram contas a receber; títulos anteriores e liquidações são preservados. Compras/despesas continuam gerando contas a pagar. Bling: topo compacto, atalho ao relatório, sugestões Full/demais lojas configuradas em Conexão Bling, valores monetários com duas casas e zeros iniciais, frete recebido e pago sugeridos iguais ao valor da nota e editáveis. Desconto manual em zero quando não fornecido pelo contrato. Confirmação pelo botão, sem caixa genérica; finalidade ausente ainda exige declaração. Imposto pela regra tributária, sem campos manuais na conferência.

## Caixa e baixa antecipada — 28/09/2026
Fluxo diário → Pagamentos pendentes e futuros → Baixar pagamento. Usar data efetiva (até hoje), inclusive antes do vencimento, com conta/valor efetivos. Pagamento parcial reduz somente o principal baixado; juros e descontos seguem explícitos. Reagendar altera previsão; estornar reabre pendência. Resumo do período independe da página: consolidado da empresa inclui títulos sem conta definida, mas quadros por banco não os distribuem arbitrariamente. Novas vendas não geram recebíveis (ADR 0022 prevalece sobre descrições históricas acima).

## Atualização 10/10/2026 — baixa com data futura
ADR 0037 substitui as orientações anteriores que limitavam a data da baixa a hoje. Informe a data desejada: o título mostra Baixa futura, a projeção usa o valor efetivo nessa data e o saldo de hoje não muda. Na data registrada, passa a realizado automaticamente. Não envia pagamento ao banco. Para desfazer antes da data, estorne: a contraparte usa a data original e a obrigação reabre, sem entrada bancária hoje. Pagamentos parciais, juros/descontos, permissões, revisão e idempotência permanecem.

## Janela e lançamentos futuros (ADR 0038)
Saldos e fluxo abre de hoje até hoje+15 dias, inclusive, com destaque visual em hoje. Novo crédito/débito permite data futura: registrado uma única vez na projeção, sem aumentar/reduzir o saldo realizado antes da data. Estorno mantém regras da baixa futura (ADR 0037).

## Revisão funcional 11/10/2026
O vencimento atual do título é a referência também nas consultas/exportações de compras
e na ficha do fornecedor. A parcela preserva o vencimento contratual, mostrado como
Original quando diferente. Excel do caixa respeita Somente realizado / Realizado + previsto;
a aba detalhada mantém ambas as posições identificadas. A grade e os cartões reutilizam
um único cálculo. Dashboard inclui contas ativas e inativas, explicitamente; fluxo só ativas.

## Estornos de créditos e débitos diretos — 16/10/2026

Estornar Novo crédito/Novo débito cancela também o título auxiliar criado pelo atalho. O valor não reaparece como previsão. Estorno de pagamento/recebimento de obrigação independente continua reabrindo o título. Livro bancário preservado. Migração 0004 corrige títulos auxiliares antigos em todas as contas quando identificados pelo UUID do atalho, totalmente estornados e sem alterações posteriores (revisão 2); títulos reagendados ou reutilizados ficam preservados para conferência. Cada reparo gera auditoria. A visão Realizado + previsto continua incluindo compromissos legítimos; Somente realizado corresponde ao saldo efetivo do extrato.


### Fornecedor nos pagamentos pendentes (23/10/2026)

Saldos e fluxo de caixa e pendências da conta exibem fornecedor/favorecido abaixo da descrição. Usam o nome gravado no título; para título antigo vazio de compra, consultam o fornecedor da compra vinculada. Títulos de compra continuam gravando o nome do fornecedor em cada parcela e rejeitam fornecedor sem nome. Não altera valores, vencimentos ou liquidações.


## Conferência com Bling
Extrato externo persistido por conta e comparação líquida por dia/período, com saldo de abertura independente e cobertura validada. Atualização em segundo plano ao abrir; manual por período preservada. Sem alteração do livro local. Ver ADR 0057 e BLING_SETUP.md.

## Baixas e compromissos — novembro/2026 (ADR 0058)

Em Títulos e na ficha da despesa, **Baixar total ou parcial** permite informar o principal da baixa; valor efetivo acompanha principal + juros − desconto, podendo ser corrigido. Histórico e saldo restante são preservados.

**Pagar no vencimento** registra imediatamente a baixa do saldo restante na conta escolhida, com data igual ao vencimento. O operador agenda o pagamento no aplicativo do banco. Para desfazer uma baixa, estorne a operação. Programações criadas antes desta versão conservam a autorização anterior até o vencimento. Em **Revisar baixa automática**, o operador também pode confirmar a baixa desde já ou desativar a programação. Ver ADR 0064.

**Somente realizado** inclui baixas registradas com data futura nas respectivas colunas. **Realizado + previsto** acrescenta apenas valores ainda não baixados e transferências previstas, sem duplicação. O saldo de hoje considera movimentos datados até hoje. Cada parcela em aberto entra no vencimento pelo principal restante. Na consulta de todas as contas, a linha Sem conta definida inclui as previsões sem banco nos totais diários da empresa.

Compras a pagar usa **Todas não canceladas** por padrão. Compromissos incluem baixas de hoje e futuras: saem da soma no dia seguinte à data de pagamento. O saldo ainda disponível para pagar permanece separado. Grupos por mês/fornecedor abrem expandidos. Exportação respeita a mesma regra.

## Datas dos cartões de caixa — 16/11/2026

O cartão **Saldo realizado das contas ativas hoje** usa a data local de hoje, mesmo quando ela está fora do período filtrado. O cartão **Projeção das contas ativas até** usa o último dia do filtro. Ambos respeitam a conta selecionada e excluem contas inativas. A matriz continua seguindo as datas e a visão selecionadas.

17/11/2026: ações da conta permanecem disponíveis no modal. Após lançar, o extrato retorna no mesmo modal; fechar atualiza a origem. Conferência Bling permite trocar de conta e solicita atualização em segundo plano a cada abertura, preservando histórico. Indicador ao lado do banco compara saldos de hoje: verde exige última consulta concluída hoje, cobertura completa e diferença zero; não certifica cada lançamento.

Retiradas de sócios: classificação financeira específica, fora da DRE, relatório por data da baixa com filtro de conta/período, saídas, devoluções/estornos e líquido, detalhado por mês e favorecido. Baixas parciais contam somente o efetivamente movimentado; estorno entra na sua data. Movimentos antigos genéricos precisam de reclassificação auditada do título, sem repetir pagamentos. Não identifica retiradas pelo texto da descrição.

## Parcelas e tributos de compra — 19/11/2026

**Cancelar somente este título / parcela** permite cancelar parcela de compra em aberto e sem baixa ativa, com motivo e permissão financeira. As demais parcelas permanecem intactas. Valor contratual e compra/estoque não são recalculados; cancelamento não é desconto da aquisição nem devolução física. Para parcela com baixa, estorne primeiro. Cancelamento integral posterior preserva parcelas que já estavam canceladas.

ST/DIFAL recolhidos fora da NF podem ser registrados pela compra como obrigações fiscais próprias, sem ligação com parcelas do fornecedor. Informe credor fiscal, vencimento e conta prevista. Não cria saída bancária; liquide no financeiro. Classificação patrimonial evita duplicar os custos já incorporados. Não relance como despesa operacional.

## Classificação do título e análise de caixa

Em **Novo título**, **Novo crédito** e **Novo débito**, escolha a classificação no grupo correspondente. A ajuda abaixo do campo explica o efeito econômico. Despesas operacionais são lançadas em **Despesas**. Se já houver título de compra, despesa, comissão ou imposto para a obrigação, abra esse título e use a baixa integral ou parcial.

Fretes de venda e de compra, impostos, comissões e taxas já apropriados afetam apenas o caixa pelo principal. O mesmo vale para amortização de principal, aquisição de imobilizado e aporte de sócio. Juros adicionais e descontos continuam com a política de liquidação do ADR 0013. A abertura exige origem anterior ao corte e marcação de pendência no título. Créditos e débitos diretos representam movimentos na conta e não criam saldos de abertura.

No fluxo, escolha uma classificação ou **Resumo de todas as classificações**. Pago e recebido usam a data, a conta efetiva e o valor líquido do movimento bancário. Estornos reduzem a coluna da direção original na data do estorno. A pagar e a receber mostram o principal ainda pendente. Na visão realizada, o período seleciona o vencimento dessas pendências. Na projeção, as vencidas são trazidas para hoje. A conta autorizada para pagamento no vencimento tem prioridade sobre a conta prevista. Baixas futuras aparecem na data registrada e apenas o saldo restante continua previsto. Transferências entre contas não pertencem a uma classificação de título.

O histórico da conta aceita o mesmo filtro e conserva os cartões de saldo integral da conta. Em **Contas a pagar e receber** e nas parcelas de compra, o período seleciona vencimentos. No extrato por classificação do fluxo, o período seleciona movimentos bancários e pendências pelas regras acima. Os filtros acompanham as exportações Excel e PDF.

O administrador pode **Reclassificar título** na ficha, inclusive após a baixa. O histórico registra usuário, motivo, data e classificação anterior e nova. A reclassificação altera a leitura gerencial do título nos relatórios. Se a origem for uma despesa, a competência continua determinada pela categoria da despesa. A migração não reclassifica títulos antigos.

14/12/2026 — O detalhe diário e o extrato bancário exibem o favorecido do título. Na ausência desse nome, compras antigas usam o fornecedor da parcela. A descrição do título aparece quando difere da observação da baixa ou do motivo do estorno. O detalhe diário também identifica o favorecido nos títulos previstos.
