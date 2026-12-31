# 0195 — Regras operacionais de alertas por empresa

Decisão de 31/12/2026. Etapa 10, PR #291. Complementa as ADRs 0161 a
0164, 0168 e 0171. Substitui a regra de configuração compartilhada da
ADR 0168 para estoque, margem e vencimentos. A main de referência é
1f5bdaacc3941f3f66323458bb2a3999cedca4dd.

## Motivação e migração

Uma alteração na antecedência de vencimentos na Mercadovet também afetava a
Agro. A central separava leituras e preferências, mas a Agro dependia da
administração de outra empresa para habilitar um tipo ou atualizar a fila.

A migration notifications.0004_agro_operational_alerts mantém intacta a
tabela original de configuração. Ela cria uma relação exclusiva do 3.0
com chave para a empresa 2 e limite de 90 dias. Se a Agro já existir,
copia uma vez as regras operacionais até então comuns. A última execução
começa em branco. Para uma Agro cadastrada posteriormente valem os padrões
da aplicação até o primeiro salvamento ou processamento. Ler a tela
não cria configuração nem alerta.

Os dados de backup e o indicador de monitoramento continuam na instalação,
sob administração da Mercadovet. A configuração reutiliza core.manage_alerts.
O ensaio sobre o laboratório anterior detectou as quatro permissões
automáticas do Django. A nova tabela dispensa essas permissões sem modificar
a comparação de auth.permission. Ela não participa da captura do 2.0. Reverter a migration descarta os parâmetros exclusivos da Agro. Antes
de eventual retorno em laboratório, registrar esses parâmetros. Não há
exclusão do histórico de notificações, preferências ou leituras na mudança.

## Processamento e permissões

A atualização manual confere a permissão core.manage_alerts, a empresa
ativa e um único marcador correspondente à sessão. Executa somente a
empresa selecionada e registra a ação. O comando interno continua atendendo
as duas empresas ativas em modo multiempresa. Cada uma usa seus parâmetros
e horário. O bloqueio transacional, a unicidade por titular, tipo e origem
e o tratamento de revisão continuam em vigor. O Grupo não configura
nem processa notificações.

A API identifica a empresa e conserva o mesmo filtro da central. Os
atalhos de estoque e margem abrem o produto e a venda quando o perfil
pode consultá-los. Com acesso ao relatório e à margem, sem permissão sobre
a venda individual, a Agro abre o relatório por data e número de nota.
O planejamento volta a permitir a consulta do SKU na Agro. O parâmetro
origin_company detecta troca de contexto nos links compartilhados. Ele não
define o titular nem substitui permissões.

## Outras operações da etapa 10

A edição e o histórico de contato permanecem na carteira do CNPJ.
A interação repetida preserva o indicador e o agendamento. A inativação
retira o atalho do WhatsApp. A conferência não envia mensagem.

A edição do nome da categoria e da regra preserva os dados históricos da
despesa e o vínculo com o título. A DRE conserva uma única apropriação.
O planejamento considera estoque, saídas, estornos e reposição do titular.
A cotação continua restrita a itens elegíveis, sem criar compra. O Grupo
não emite uma cotação conjunta. Nenhuma regra de cálculo foi alterada.

## Validação

Usar PostgreSQL sintético. Exercitar migração com histórico anterior,
preferências, repetição, prazo, restrições no banco, troca de aba, revogação,
atalhos de origem e ausência de efeitos no Financeiro. Executar o cenário
móvel no Chromium e as regressões de CRM, Despesas e Compras. A matriz
de paridade registra os testes de cada operação. Não ativar agendas no
laboratório, acessar o banco real ou habilitar integrações externas.
