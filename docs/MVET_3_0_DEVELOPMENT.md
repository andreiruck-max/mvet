# MVet 3.0 — laboratório (PR 0)

Base: `develop/mvet-3.0`. Esta fase prepara infraestrutura, sem implementar
multiempresa e sem migrations novas. A base 51a8435 precede as últimas melhorias
2.0: antes da migração empresarial, reconciliar essas melhorias com regressão,
sem incorporar alterações silenciosamente nesta PR.

## Isolamento

Clone separado em `C:\Mercadovet\mvet3`, nunca na pasta operacional `mvet`.
Docker Desktop e Python 3.12 disponíveis. Não usar o atualizador 2.0 neste clone.
O Compose `compose.mvet3.yml` é independente, não um override do Compose 2.0.
Projeto `mvet3`, rede interna `mvet3_lab`, volume `mvet3_lab_pgdata`, banco/usuário
`mvet3_lab`, host `lab-db`, HTTP **127.0.0.1:8001**; PostgreSQL sem porta publicada.
Não há bind mount, `.env` operacional ou worker automático. Cookies de sessão e
CSRF têm nomes próprios para não derrubar a sessão do 2.0 no mesmo navegador.

`config.settings_mvet3` fixa identidade do banco, limpa credenciais Bling e
bloqueia transporte HTTP, OAuth e XML, inclusive com tokens em uma cópia do banco.
Rede Docker interna fornece segunda barreira contra saída externa. O build precisa
acessar os registros de imagens/dependências; isso ocorre antes da execução do app.
Apenas o gateway Nginx sem credenciais usa também a rede de entrada e publica a
porta 8001. Ele encaminha HTTP exclusivamente ao lab-web; não é proxy de saída.
Não acrescentar segunda rede ao app/banco, nem usar host networking ou credenciais reais.
O bloqueio não cria escopo empresarial: isso pertence às próximas PRs.

## Inicialização com dados sintéticos

No Windows com Docker Desktop iniciado, abra o PowerShell em uma pasta de desenvolvimento. Para criar um clone exclusivo na primeira instalação:

```powershell
git clone --branch develop/mvet-3.0 https://github.com/andreiruck-max/mvet.git C:\Mercadovet\mvet3
cd C:\Mercadovet\mvet3
```

Se esse clone já existir, entre nele e atualize a branch `develop/mvet-3.0` com `git pull --ff-only`. Para preparar e iniciar o laboratório:

```powershell
python scripts/mvet3_lab.py start
```

O comando cria a configuração local na primeira execução, verifica a identidade do banco, aplica migrations e prepara os cadastros. As execuções seguintes reutilizam as credenciais e o volume do laboratório. Quando o terminal indicar que falta o primeiro usuário, execute:

```powershell
python scripts/mvet3_lab.py create-login
```

Escolha seu nome de usuário e senha no terminal. Abra http://127.0.0.1:8001/entrar/ no mesmo computador. A conexão com o Bling fica bloqueada no laboratório. Para conferir o banco, use `python scripts/mvet3_lab.py audit`. O comando `restore-test` valida a restauração de um dump sintético.

## Restauração e retorno

`restore-test` cria um banco temporário com UUID no PostgreSQL do laboratório,
restaura um dump do próprio laboratório e compara contagens de empresa/migrations.
Remove apenas esse banco temporário ao terminar. Esse teste não comprova integridade
do backup real, saldos ou estoque: o checkpoint 2.0 continua separado. A homologação
com dados reais e baseline completo é etapa posterior; não carregar dumps de
produção nesta PR nem publicar dados, tokens ou arquivos comerciais.

Para parar: `python scripts/mvet3_lab.py stop`. Volume preservado. Não há comando
que remova volumes ou restaure sobre o banco ativo. Retornar à versão anterior do
código do laboratório não modifica o 2.0. Não implantar este ambiente em produção.

## Validação

Workflow `Tests`: regressão existente PostgreSQL 16, migrations, setup, arquivos
estáticos, Chromium e PowerShell. Workflow `MVet 3 laboratory`: build real Docker,
auditoria, migrations sintéticas, restauração isolada, HTTP porta 8001, bloqueio de
egress e login Chromium com cookie próprio. Testes de transporte em
`apps.integrations.test_lab_isolation` verificam bloqueio antes de rede/credenciais.
Resultados efetivos devem ser consultados na PR; configuração de CI não significa
que os testes passaram. Não há teste do Docker Desktop na máquina operacional.

## Fundação cadastral (PR 1a)

No laboratório, master acessa Empresas · preparação 3.0 e os vínculos na tela do
funcionário. MVet Agro permanece inativa. Cadastro não libera operação multiempresa.
A migration de carga preserva registros existentes e não possui reversão destrutiva;
antes de atualizar laboratório com dados próprios, guardar checkpoint. ADR 0062.

## Ativar a MVet Agro no laboratório

No contexto Mercadovet, entre como master em **Configurações → Empresas · preparação 3.0**. Edite a MVet Agro, informe o CNPJ, salve e clique em **Ativar contexto da MVet Agro**. No seletor de empresa, escolha a Agro e abra **Consultar contas a pagar da empresa**. Para funcionários, habilite o vínculo com a Agro e a permissão de visualizar contas e saldos financeiros.

A migração preserva a situação atual de cada cadastro. Desativar o contexto no mesmo formulário conserva os títulos e os movimentos registrados. O acesso dos funcionários é reavaliado a cada requisição. A Agro ativa também pode fornecer estoque à Mercadovet no fluxo de regularização documentada. No contexto Agro já é possível conferir o XML interempresa, vincular produtos, registrar a transferência de propriedade e lançar as duplicatas no contas a pagar.

## Contas bancárias da Agro

Com a Agro ativa, selecione seu contexto e abra **Contas bancárias da Agro**. A consulta requer acesso financeiro à empresa. O cadastro e a edição exigem também as permissões de operação financeira e gestão de contas na Agro. Informe a data e o saldo de abertura da conta. O mesmo nome pode existir em cada CNPJ. Telas, projeções, formulários e vínculos Bling da Mercadovet usam suas próprias contas. Para registrar uma baixa, abra a parcela de NF interempresa em Contas a pagar e selecione a conta efetiva. O filtro Pagas permite consultar e estornar o pagamento.

## Controle de paridade por operação

Em cada entrega, revisar as rotas, os caminhos alternativos e os testes por
empresa. Consultar a [ADR 0176](adr/0176-inventario-funcional.md) para gerar
a matriz técnica e atualizar evidências. O teste do middleware valida o escopo
da rota. Os testes dos serviços e da interface devem validar os efeitos.

## Indicadores por empresa

Na seleção de contexto da Agro, abra **Dashboard da MVet Agro**. As consultas e a
ordem dos cartões pertencem ao contexto atual. Reabra a página se outra aba tiver
mudado a seleção. O canal só filtra indicadores de vendas. A evolução usa a data
de corte da empresa. Aplique core.0020 na cópia de desenvolvimento (ADR 0177).

## Indicadores do Grupo

Selecione Grupo e abra **Indicadores do grupo**. Confira o resultado pela DRE
do mesmo período. O caixa considera contas ativas. As obrigações pertencem a
cada CNPJ. A API de consulta em /api/v1/grupo/indicadores/ segue as mesmas
permissões e não aceita gravações. Consulte a ADR 0178.

## Comparação no Dashboard do Grupo

Preencha as duas datas de comparação ou deixe ambas em branco para usar o ano
anterior. O segundo período não substitui o principal. Selecione o canal pelo
nome e empresa. Use as setas para ordenar os indicadores neste navegador.
Na Agro, clique no cartão de compras ou de compras a pagar para abrir as linhas
que formam o total. Os filtros de data têm bases diferentes (ADR 0179).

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

### 29/12/2026 — Etapa 3, correções após confirmação (#278)

Referência 2.0 em 1f5bdaa. A Agro usa as mesmas rotas comerciais e de CMV
e mantém os comandos próprios de rascunho, confirmação e cancelamento.
A tela unificada (#276) reúne histórico e recuperação (#277). Ver ADR 0182.
Conferir o ciclo de venda, correção, devolução, reembolso e estornos na suíte
ManualAgroTests e os casos Bling e interempresas em AgroReviewTests.

A etapa seguinte trata da administração dos planos de comissão. O cadastro
de parceiros e os pagamentos permanecem separados da correção da venda.
Homologação com dados reais, infraestrutura de captura e implantação dependem
de autorização. Nenhuma conexão operacional é necessária para estes testes.

### 29/12/2026 — Etapa 4, cadastro, seleção e consulta própria (#279)

Migração commissions 0012. Adapta o fluxo das ADRs 0051, 0053 e 0059 à
estrutura de planos da Agro. Ver ADR 0183 para regras de titularidade,
percentuais e preservação de vínculos. Não há acesso ao Bling real ou ao banco
operacional. A homologação real continua separada dos testes sintéticos.

### 29/12/2026 — Etapa 4, revisão após confirmação (#280)

Aplicar commissions 0013 em banco isolado. A ADR 0184 cobre revisão
individual, parcelas, corte mensal e conferência em lote. Regressão
direcionada com apps.sales.test_agro_manual, apps.integrations.test_agro_review,
comissões e contextos. Em navegador, AgroManualBrowser.test_agro_explicit_zero
percorre cadastro, venda com zero, ajuste, reprogramação e conferência.
O vínculo de títulos de comissão e a homologação cruzada dos demonstrativos
continuam na etapa 4. Nenhum procedimento de produção foi liberado.

### 29/12/2026 — Etapa 4, vínculo financeiro (#281)

Aplicar commissions 0014 após 0013. A ADR 0185 descreve titularidade,
reconciliação, exigências de baixa e tratamento de históricos sem vínculo.
Reproduzir os casos test_agro_linked de ManualAgroTests em PostgreSQL
isolado. A mudança não inclui agendador, integração externa ou criação
automática de dívida. A matriz mapeia commission_link_title à rota da Agro.

### Etapa 4 — Demonstrativos da Agro (#282)

ADR 0186. Sem migration. Para reproduzir em PostgreSQL isolado, executar
`python manage.py test apps.sales.test_agro_manual -k test_agro_statement`.
Conferir os três tipos em PDF e Excel, inclusive após uma revisão tributária.
Comparar o saldo com o livro e o principal com as baixas efetivas. Na Agro
não há rateio do pagamento do parceiro por nota.

### Etapa 5 — Fornecedores (#283)

Compras → Fornecedores na Agro. A rota agro_supplier_summary exige a
permissão de relatório e retorna total, contagem, última compra, média e
saldo em aberto no formato do resumo original. Ver ADR 0187. Reproduzir
com `python manage.py test apps.integrations.test_agro_review -k test_agro_supplier`
em laboratório isolado. Sem migration. O fluxo manual externo ainda precisa
de compatibilização das restrições de origem e dos serviços de estoque.

### Etapa 5 — Compras externas manuais (#284)

ADR 0188 e migration purchases 0025. Em laboratório sem rede Bling,
executar `python manage.py test apps.purchases.test_agro_manual`.
Conferir também os testes de importação, baixas, estornos, exportações e
compatibilidade histórica. A compra manual usa as ações da Agro e mantém
as restrições das rotas originais. Não habilitar pagamentos automáticos
ou importações reais em laboratório.

### Etapa 5 — Títulos fiscais da Agro (#285)

ADR 0189. Aplicar finance 0024 após purchases 0025 em laboratório.
Reproduzir com `python manage.py test apps.purchases.test_agro_manual -k test_tax`.
Verificar a criação do título sem lançamento bancário, o vínculo na compra,
a baixa e o estorno pelo Financeiro. As permissões de compras e de criação
de títulos são cumulativas. Não usar credenciais operacionais.

### Etapa 5 — ADR 0190

Em PostgreSQL isolado, aplicar purchases 0026 a 0028 após finance 0024.
Executar com BLING_NETWORK_ENABLED=0 e dados sintéticos.

    python manage.py test apps.purchases.test_agro_manual apps.integrations.test_agro_review apps.inventory.test_agro_planning

Conferir o rateio líquido, a DRE por competência, a ausência de título
no cancelamento de rascunho e as permissões locais de fornecedor e cotação.

### Etapa 6 — ADR 0191

O catálogo da Agro usa agro_inventory e os formulários de estoque usam o
titular validado em sessão. O contrato inventory_company acompanha os POSTs.
A seleção de empresa não habilita operações no Grupo. Não houve migration.

Reproduzir em PostgreSQL isolado com BLING_NETWORK_ENABLED=0.

    python manage.py test apps.inventory.test_agro_operations apps.integrations.test_agro_stock apps.purchases.test_agro_invoices apps.reporting.test_intercompany
    python manage.py test apps.integrations.test_agro_review -k coverage
    python manage.py test apps.integrations.test_agro_review -k agro_needs

Executar também o cenário de navegador test_agro_inventory_and_scoped_entry
com MVET_BROWSER_TESTS=1. A homologação real continua separada da CI.

### Etapa 7 — ADR 0192

Aplicar finance.0025 apenas no PostgreSQL isolado. Manter BLING_NETWORK_ENABLED=0.
O contexto de empresa determina o titular da API diária. Novas ações da
Agro usam company=2 e validação de titular e de permissões no servidor.

    python manage.py test apps.finance apps.sales.test_agro_manual apps.purchases.test_agro_manual apps.expenses.test_agro_manual apps.integrations.test_agro_review apps.reporting.test_intercompany apps.reporting.test_exports apps.core.test_functional_inventory apps.core.test_modals apps.accounts.test_company_context
    python manage.py test
    MVET_BROWSER_TESTS=1 python manage.py test apps.finance.test_browser apps.expenses.test_browser

Conferir a matriz com o checkout auditado do 2.0 e o parâmetro --check de
scripts/parity/functional.py. Os resultados de CI ficam no PR #288.

### Etapa 8 — ADR 0193

PR #289. Base de desenvolvimento 129d7ac3. A migration integrations.0020
preserva o formato da tabela de sugestões na migração histórica e acrescenta
validação de titular dos canais. A conferência de vendas e compras da Agro
usa a rota bling_bulk e o detalhe bling_agro_review. O Grupo não executa
decisões de fila. Manter as credenciais reais fora do ambiente de ensaio.

Executar apps.integrations em PostgreSQL com transportes simulados, incluindo
AgroReviewTests, AdapterTests, ScheduleTests, BankTests e BulkTests. Exercitar
BlingBrowser com Chromium. Conferir o inventário de rotas com --check e o
arquivo parity_evidence.csv. O ensaio de migração histórica e o de CDC do PR
não autorizam ativação de captura no banco real. A próxima etapa é a DRE.

## Etapa 9 — DRE, relatórios e exportações

PR #290, base bc30f5c1, ADR 0194. Não requer migration. Exercitar
apps.reporting, apps.sales.test_agro_manual, apps.sales.test_cost_corrections,
apps.integrations.test_agro_review, apps.purchases.test_agro_manual,
apps.expenses, apps.finance.test_agro_parity e apps.crm.test_company_operations.
No Chromium, navegar da DRE da Agro até o lançamento e voltar à seleção.
Repetir a validação de scripts/parity/functional.py com --check sobre a
main auditada. O inventário da matriz distingue as rotas compartilhadas
das alternativas da Agro. Conferir os totais em bases sintéticas distintas
por CNPJ, mantendo os agendamentos e conexões externas desativados.

## Etapa 10 — operações e alertas por empresa

PR #291, após #290 (91e0842f). ADR 0195. Aplicar a migration
notifications.0004_agro_operational_alerts em laboratório. A tabela é
local ao 3.0. Conferir a preservação de regras em instalação existente,
as permissões de processamento e a ausência de parâmetros de backup na Agro.

Exercitar apps.notifications, apps.crm, apps.expenses, apps.inventory.test_agro_planning,
apps.purchases.test_agro_manual, apps.finance.test_agro_titles,
apps.integrations.test_agro_review e o teste de margem negativa da Agro.
Rodar também FoundationTests para a instalação vazia. No Chromium, conferir
a configuração, a atualização manual e o atalho de produto em tela móvel.
Manter bloqueadas chamadas externas, importações reais e agendas do laboratório.
Revisar a matriz por empresa e executar os quatro checks antes da integração.

## Etapa 11 — primeira entrega

PR #292 sobre a revisão 1e9763f9 do #291. Ver ADR 0196. Sem migration.
Conferir apps.accounts, apps.core.tests, apps.core.test_functional_inventory,
apps.crm.test_wallet_access, apps.sales.test_agro_configuration e os cenários
de acesso por empresa. ConcurrentSettings requer PostgreSQL. No Chromium,
entrar como funcionário exclusivo da Agro, editar a margem e abrir a troca
de senha. Revalidar matriz, laboratório, histórico e CDC. Não utilizar
credenciais nem agendamentos operacionais.

## Etapa 11 — consulta de comissões por perfil

PR #293 sobre a revisão 0da0160a do #292. Ver ADR 0197. Sem migration.
Exercitar apps.sales.test_agro_manual, apps.commissions e a matriz de
contextos. Conferir no Chromium a abertura de uma venda com recebimento
integral e o retorno aos filtros. Verificar que o teste de fornecedor
compartilhado do #292 permanece aprovado. Rodar regressão completa,
histórico, laboratório e CDC em bancos sintéticos.

## 31/12/2026 — Inventário histórico
Ver ADR 0198 e docs/INVENTORY.md. Validar os três escopos no laboratório antes de qualquer habilitação operacional.

### Etapa 11 — primeiro plano da Agro após a venda (#296)

Executar a migration commissions 0015 no laboratório e consultar a ADR 0199.
Verificar o vínculo, o saldo do parceiro e a DRE com recebimentos anteriores
e posteriores ao corte. A regressão inclui versões simultâneas, repetição
da chave, cancelamento, acesso ao cliente, falha transacional e estorno.
O roteiro pelo navegador é AgroManualBrowser.test_agro_late_assignment.

### Etapa 11 — carteira mensal e navegação por perfil (#297)

Ver ADR 0200. Sem migration. No PostgreSQL isolado, executar os módulos
apps.sales.test_agro_manual, apps.accounts, apps.commissions,
apps.core.test_functional_inventory, apps.inventory.test_group_stock,
apps.inventory.test_history e apps.inventory.test_history_owners.
No Chromium conferir EmployeeAccessBrowser.test_context_brand_and_inventory_menu
e AgroManualBrowser.test_agro_late_assignment. Regenerar a matriz contra
a cópia de fa805778 e conferir com scripts/parity/functional.py --check.
Manter bloqueados os serviços externos e a origem operacional.
