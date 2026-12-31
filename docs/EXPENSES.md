## Lançamentos e recorrências da MVet Agro

Em **Financeiro → Despesas**, confira as pendências da competência atual. Para localizar uma conta antiga ainda em aberto, escolha o período personalizado e limpe as duas datas. A origem separa despesas manuais, recorrentes e itens de consumo de compras.

1. Confira se a despesa já aparece na NF de compra. Se aparecer, utilize a parcela existente.
2. Em **Nova despesa**, informe descrição, valor, data do documento, competência e vencimento. A conta prevista é opcional e exige consulta financeira. Use o plano da Agro ou deixe a categoria em branco para aplicar as regras próprias, em ordem de prioridade. Valores sem classificação ficam para revisão.
3. Para repetir uma obrigação, marque **Despesa recorrente mensal**. Na despesa registrada, abra **Preparar próximos meses**, confira a prévia e confirme. Parar a geração preserva as ocorrências anteriores.
4. Abra o título para conferir pagamentos ou registrar baixa parcial ou integral. Em **Baixar selecionadas**, confira o valor total de cada parcela, a conta e a data antes de confirmar. Em nota mista, a parcela pode incluir mercadorias além da parte de consumo.
5. Use **Corrigir classificação** para ajustar a categoria e o centro de custo. O master pode alterar dados da obrigação com motivo. O valor deve cobrir todo o principal já baixado. Para cancelar uma despesa paga, estorne o pagamento primeiro.

A competência define quando a despesa entra no resultado. O pagamento altera o extrato na data da baixa. Depreciação e amortização não geram pagamento. Consulte a ADR 0131.

## Corrigir a competência de uma compra da Agro

O administrador pode abrir **Corrigir classificação** na linha da NF ou em Despesas da Agro. Confira a categoria da Agro, a competência e o motivo. O relatório passa a usar a classificação corrigida, mesmo quando a parcela já foi paga. A NF exibe a indicação de correção e o formulário mantém o histórico. Rascunhos e documentos cancelados ficam fora dessa ação. Consulte a ADR 0114.

## Despesas de compras da Agro

No contexto da Agro, abra **Despesas da Agro**. A tela inicia nas pendências da competência atual. Selecione **Todas** para conferir também os itens pagos. O relatório mostra a parcela do valor pago e pendente que corresponde ao item sem estoque. Use o link da NF-e para voltar à compra quando tiver permissão. Rascunhos e compras canceladas ficam fora dos totais.

## Plano de contas da MVet Agro

Selecione MVet Agro em Contexto empresarial e abra **Plano de contas da Agro**. Use **Adicionar categorias padrão da Agro** para começar com a estrutura padrão ou cadastre uma categoria por vez. Repetir a instalação preserva os cadastros existentes. A edição exige permissão para gerenciar o plano e as regras na Agro. Códigos iguais em empresas diferentes são independentes. Consulte a ADR 0112.

10/11/2026 — Despesas abre em Pendentes do mês atual (competência), inclusive ao limpar filtros, paginar sem filtros e exportar. Pagas integralmente ocultas no padrão, parciais mantidas. Vencimentos crescentes, saldo por linha e destaques textuais/visuais para vencidas e hoje. Relatório por competência e DRE preservados. ADR 0055.

Atualização 02/11/2026: edição auditada de títulos pelo master (valor, descrição, favorecido, classificação, datas, conta e observação), com motivo e histórico antes/depois. Atalho Editar nas listas de despesas e títulos; obrigação de despesa encaminha ao editor da origem. Valores liquidados e livro bancário preservados. Parcelas de compras mostram obrigação atual e valor contratual original; relatório do fornecedor e exportação acompanham o valor atual. ADR 0050.

# Despesas por competência

Em `/despesas/`, registre o valor, descrição, competência do consumo/serviço, data do documento/contrato e vencimento. Fornecedor, favorecido livre, centro de custo, observação e conta prevista são opcionais. Cada despesa cria um único título a pagar, sem movimentar banco. Pagamento parcial/integral e estorno usam o financeiro existente; nunca registrar um débito independente para pagar novamente a mesma despesa.

Competência e documento respeitam o corte da empresa. Pendências anteriores são abertura no financeiro, sem nova despesa. Vencimento não pode anteceder o documento. Pagamento antecipado de competência futura é permitido: a saída ocorre no pagamento e o relatório reconhece a competência futura.

## Plano de contas
Novo cadastro sugere o próximo código livre entre irmãos, inclusive reservando códigos inativos. Selecionar um grupo ajusta a sugestão e a natureza; código digitado manualmente é preservado. **Usar código sugerido** reaplica a sugestão. A sugestão não é reserva: se outra pessoa usar o código antes de salvar, a validação de unicidade pede a revisão. Edição de categorias existentes não renumera registros.

Em **Plano de contas e regras**, cadastre um grupo, por exemplo `04 Despesas operacionais`, natureza operacional e **Aceita lançamentos** desmarcado. Depois crie categorias analíticas como `04.01 Honorários contábeis`. Códigos têm dois dígitos por nível, até oito níveis; filhos têm a mesma natureza do pai. Não há categorias empresariais obrigatórias embutidas.

Despesas aceitam apenas categorias analíticas operacionais ou financeiras. Contas de ativo, passivo, patrimônio e receita não recebem despesas. Compra de estoque e amortização de principal continuam nos módulos próprios. Categoria utilizada permite mudar nome ou inativar; código, pai, natureza e caráter analítico ficam protegidos. Não há exclusão destrutiva pela interface.

## Classificação e correção
A nova despesa prioriza favorecido livre e opcional. O vínculo com fornecedor cadastrado fica em uma seção adicional; sem favorecido, o título usa o nome do fornecedor, como antes. Nenhum dos dois é exigido e nomes livres não criam fornecedores automaticamente. Categoria tem pesquisa por código/nome e mostra o caminho completo no plano; só oferece categorias válidas com ancestrais ativos. Filtrar as opções conserva a categoria já selecionada.

Categoria manual prevalece. Em branco, são aplicadas regras ativas por prioridade crescente, com desempate pela ordem de cadastro. Campos: descrição, favorecido ou CPF/CNPJ do fornecedor; operadores: contém, igual e começa com. Comparação ignora maiúsculas/minúsculas e espaços nas extremidades. CPF/CNPJ deve usar o mesmo formato do cadastro. Ancestral inativo também desabilita a categoria. Sem correspondência, a despesa fica **A classificar**, separada no relatório.

Despesa guarda cópia do caminho/natureza da categoria e da regra aplicada. Renomear categoria ou editar regra não altera histórico. **Corrigir classificação** exige motivo e versão atual; permite categoria manual ou reaplicação explícita das regras atuais. A revisão conserva valores anteriores/novos, usuário e horário. Pode corrigir despesa paga: relatório muda, dinheiro e competência permanecem iguais.

Master pode usar **Editar despesa** para corrigir valor, competência, documento e demais campos, informando motivo. O título acompanha a edição e o histórico guarda antes/depois. Valor não pode ficar abaixo do principal liquidado; documento não pode ultrapassar pagamento existente. Para corrigir pagamentos, estorne e baixe novamente. Cancelamento cancela também a obrigação; não apaga histórico. Não se pode cancelar apenas o título vinculado deixando despesa ativa.

## Recorrência mensal
Marque **Despesa recorrente mensal** na criação. Em **Preparar próximos meses**, escolha de 1 a 24 meses e confira a prévia antes de confirmar. Competência e vencimento avançam com base nas datas originais; dia 31 usa o último dia de meses curtos e volta a 31 quando disponível. Data do documento/contrato original é conservada.

Cada ocorrência cria sua despesa e obrigação, sem pagamento. Categoria manual é conservada; classificação automática é conferida pelas regras atuais na prévia. Alteração relevante entre prévia e confirmação exige nova conferência. A geração usa índice de mês único e transação: repetir não duplica; meses cancelados não são recriados. **Parar novas ocorrências** preserva as já geradas. Para alterar valor/padrão futuro, pare a série e registre nova base.

Esta fase oferece geração mensal por confirmação humana. Agendamento automático, outras periodicidades e edição em lote não estão implementados.

## Consulta e permissões
Filtros por competência (períodos rápidos ou datas), categoria/subcategorias, fornecedor, descrição/favorecido, centro de custo e situação. Lista paginada. Relatório agrupa cópias históricas e separa despesas operacionais, financeiras e não classificadas, incluindo valores pagos ou pendentes conforme filtros. Canceladas são excluídas do resultado.

`operate_expenses`: lançar, consultar registros, corrigir/cancelar e gerar recorrência. `manage_expense_rules`: plano e regras. `view_expense_reports`: consolidados por competência, inclusive API. Operar despesas não concede acesso a bancos nem relatório consolidado. ADMINISTRADOR/FINANCEIRO recebem os três; GERENCIAL recebe consulta consolidada. Backend verifica cada rota e serviço.

## Integração com a futura DRE
Usar Expense ativo por competência e natureza histórica. FinancialTitle associado representa obrigação, não nova despesa; seu rótulo financeiro básico não substitui o plano de contas. Despesas financeiras ficam separadas do EBITDA. Juros adicionais na liquidação precisam ser reconhecidos uma única vez pela política da Fase 7, sem repetir despesa financeira já cadastrada. Não classificados devem ficar visíveis, sem atribuição silenciosa ao operacional. O relatório desta fase não é uma DRE completa.

## Integridade
Decimal/NUMERIC 18,2, chave idempotente/fingerprint, mutex transacional comum, título/despesa/auditoria atômicos e revisão otimista. PostgreSQL impede edição de valores/datas de despesa, exclusão, reclassificação sem revisão correspondente e edição de revisões. Sem CRUD transacional no admin. Testes incluem concorrência, rollback, histórico, permissões, CSRF, recorrência e interface Chromium.

## Plano Mercadovet — 10/10/2026
O atualizador instala o plano por `install_mercadovet_chart`; repetir não duplica. Códigos conflitantes recebem alternativa livre e categorias já utilizadas são preservadas. A instalação não reclassifica despesas históricas. Grupo patrimonial permite filhos de naturezas diversas; nunca lançar principal de financiamento como despesa. Juros são financeiros. Tributos, taxas, fretes e comissões já computados nas vendas não devem ser repetidos em Despesas.

Depreciação/amortização: selecione a categoria específica em Nova despesa e informe a competência. Não gera título nem banco. A DRE deduz após o EBITDA. Registro é manual por competência, sem recorrência financeira. Categoria Pendente de classificação mantém resultado parcial, sem dedução automática do operacional. ADR 0037 prevalece sobre as limitações de naturezas descritas acima.

## Despesas — cartões e filtros automáticos (16/10/2026)

Lista de despesas mostra total registrado, principal liquidado (incluindo baixas futuras), saldo pendente e saldo vencido sobre todos os registros filtrados, antes da paginação. Canceladas e despesas sem movimento financeiro são destacadas separadamente quando presentes; canceladas não compõem o total registrado. Juros e descontos não são confundidos com o principal. Cartões exigem view_expense_reports, preservando a permissão de consolidados. Seleções/datas aplicam filtros automaticamente; textos após pausa de 700 ms, na lista e no relatório. Botão continua disponível sem JavaScript.

Cartões de totais usam faixa compacta no computador e duas colunas no celular, mantendo as explicações das baixas futuras e do saldo vencido.

## Edição e baixa conjunta
Na ficha, **Editar despesa** (master) permite alterar os campos comerciais, vencimento e conta prevista, com motivo obrigatório. Conta prevista não transfere pagamentos anteriores. Alterar categoria conserva revisão; manter a categoria preserva sua classificação histórica. Converter entre obrigação financeira e depreciação sem título exige cancelar/registrar. Edição da base não altera ocorrências já geradas. Canceladas não são editáveis.

Na lista, marque as despesas pendentes ou **Selecionar pendentes desta página** → **Baixar selecionadas** → escolha conta/data → **Conferir baixa** → **Confirmar baixa**. A conferência mostra soma e categoria de cada despesa. Baixa integral dos saldos pendentes, com lançamentos individuais na mesma conta/data; categorias permanecem independentes. Para parcial/juros/descontos, abra o pagamento individual. Não inclui outras páginas automaticamente. Se houver alteração durante a conferência, todo o lote é recusado. Repetir a confirmação não duplica. Baixas futuras só impactam caixa na data escolhida. Exige permissões de operar despesas, financeiro e pagar títulos. ADR 0046.

## Pagamento parcial e no vencimento

A ficha da despesa abre diretamente o pagamento total/parcial do título. Informe o principal que está baixando; o restante continua pendente. No título, Pagar no vencimento autoriza o worker a baixar o saldo restante na conta escolhida. É registro interno: não envia pagamento ao banco. Veja ADR 0058.

## Transição MVet 3.0
Plano de contas e regras de classificação têm empresa proprietária (ADR 0074),
ainda restrita à Mercadovet. Nenhuma despesa histórica é reclassificada.

## Verificação multiempresa da etapa 10

Ao renomear uma categoria ou editar uma regra da Agro, as despesas já
apropriadas conservam a classificação histórica e o título original.
Conferir a origem das compras mistas e a competência pelo relatório.
A alteração de cadastro não gera pagamento nem novo lançamento na DRE.
Ver AgroExpenseTests e ADR 0195.
