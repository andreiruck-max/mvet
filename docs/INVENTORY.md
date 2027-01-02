MVet Agro — O estorno da última devolução ativa restaura os movimentos originais com sinal inverso. Movimentações posteriores ativas do produto impedem a reversão. A devolução de todo o saldo não cancela a venda. ADR 0130.

MVet Agro — A devolução parcial recompõe o depósito de venda na data da confirmação pelo consumo original e custo proporcional corrigido. A composição atual do kit não altera os componentes devolvidos. ADR 0129.

## Compra externa da Agro

O recebimento aumenta a quantidade física e o saldo da Agro no depósito. A avaliação da Mercadovet permanece separada. Ao cancelar uma compra recebida, o MVet registra o movimento inverso na data atual no depósito original. Movimentos posteriores ativos do mesmo produto na Agro bloqueiam o cancelamento, inclusive em outro depósito. Consulte as ADRs 0108 e 0110.

09/11/2026 — Planejamento permite filtrar pelo fornecedor da última compra recebida ou sem histórico e agrupar por fornecedor, com SKU dentro de cada grupo. Filtros salvos e aplicados antes da paginação; cotação segue filtro e ordem e inclui fornecedor quando agrupada.

09/11/2026 — Planejamento: sugestão arredondada para cima em unidades inteiras, inclusive PDF/Excel; tela mostra preço unitário, fornecedor e data da última compra recebida (qualquer depósito), sem bonificações/canceladas. Preço da nota antes de descontos/rateios, sem inferir quitação. Cotação externa preserva somente produtos e quantidades. ADR 0054.

## Bling — comparação de estoque, preço e cadastro (20/10/2026)

Estoque → Conferir com Bling, exclusivo master: saldo físico por depósitos escolhidos e preço de venda lado a lado, diferenças destacadas, busca e paginação. Correção individual nos dois sentidos com prévia, motivo, releitura e histórico; falha ambígua não é reenviada. Preço fixo opcional preserva valor exato importado; estoque usa movimentos atuais sem reescrever CMV. Catálogo externo permite cadastrar produto com revisão de descrição/preço e estoque opcional mediante custo informado. ADR 0048. Requer novos escopos e reautorização; homologação real ainda depende da instalação do usuário.

Atualização 20/10/2026: planejamento inclui Marcar todos desta página, Desmarcar todos e contagem da seleção para exportação. Ações selecionam o modo de exportar itens marcados; todos os filtrados de todas as páginas continuam disponíveis no seletor.

Atualização 20/10/2026: planejamento permite Exportar Excel/PDF. Marque os produtos de cada fornecedor e use “Itens marcados nesta página”, ou escolha “Todos os produtos filtrados (todas as páginas)”. Seleção é reiniciada ao navegar/filtrar. Arquivo para cotação inclui SKU, produto, unidade, quantidade sugerida e parâmetros; não transmite custos nem cria pedido. Não há inferência automática de fornecedor. Requer export_purchases. Limites: 2.000 linhas PDF, 10.000 Excel, com erro explícito sem truncamento.

Atualização 19/10/2026: Planejar compra inicia em **Somente o que precisa comprar** (sugestão maior que zero), com opção **Todos os produtos** lembrada na sessão. Seleção aplica automaticamente e filtra antes da paginação. Cartões continuam mostrando todos os produtos analisados, os que têm sugestão e os fora de linha; produtos fora de linha não têm sugestão, mesmo marcando sua exibição. Cálculo de reposição preservado.

# Estoque — contrato para Fase 2
Regra mais recente (ADR 0029): confirmação de venda permite saldo negativo com último custo local conhecido. Sem referência, informar Correção de custo. Reposição concilia diferença de custo por movimento e resultado da empresa; não altera CMV. Saídas avulsas continuam exigindo saldo. Esta política substitui referências históricas a bloqueio absoluto de negativo abaixo.
Atualização 07/10/2026: catálogo e exportação iniciam com saldo positivo, desmarcável. Planejar compra reúne saldo por depósito, vendas não estornadas, mínimo e compras confirmadas a receber. Produtos zerados e sem movimentação registrada por N dias (30 padrão) ficam fora apenas do planejamento. Sem histórico permanecem; filtros de prazo são lembrados na sessão. Ver ADR 0026 para cálculo e limites.
Estado: implementado no PR #11, com backend PostgreSQL e fluxo visual aprovados no [CI](https://github.com/andreiruck-max/mvet/actions/runs/35041612447).
- Cadastro manual de SKU único, produto, marca, categoria, unidade, mínimo e status.
- Abertura em 15/09/2026 por movimento, quantidade e custo informados; sem lançamento de resultado.
- Locais de estoque separados; custo médio global por produto.
- Cada movimento registra quantidade, valor e custo, ator, data efetiva, horário de criação, tipo, origem, referência e observação.
- Entrada pondera custo: (valor anterior + valor recebido) / quantidade final.
- Quantidade 4 casas; custo/valorização 6; Decimal sempre. Última saída absorve resíduos.
- Confirmar saída sob lock de produtos por ID crescente. Saldo insuficiente bloqueia a operação inteira.
- Transferência conserva quantidade/valor globais. Fracionamento baixa origem e credita destino com custo proporcional; custos acessórios futuros serão explícitos.
- Kit virtual baixa componentes. Cancelamento reverte componentes efetivamente baixados, independentemente de composição futura.
- Livro imutável com reversões. Não recalcular CMV histórico.
- Aberturas após início de movimentações exigem validação de corte, sem aplicar vendas antigas duas vezes.

Testes de aceite: abertura/entrada/média/saída/negativo/local/transferência/fracionamento/kit/cancelamento e duas saídas concorrentes em PostgreSQL.

## Base inicial autorizada
Por orientação do usuário em 15/09/2026, utilizar SKU, descrição, quantidade e custo médio da aba ESTOQUE MVET de ERP Mvet(2).xlsx como saldo atual de referência para desenvolvimento. Não exigir nova contagem prévia. A autorização abrange somente estoque, sem migração integral das demais abas.

Registrar movimentos de abertura em 15/09/2026, sem efeito na DRE, como posição anterior às novas operações do sistema. Não reaplicar automaticamente vendas antigas. Validar inconsistências e duplicidades, produzir relatório e garantir idempotência da carga. Dados comerciais e planilha ficam fora do Git, em ambiente privado.

Disponibilizar ajustes de acréscimo e redução com motivo obrigatório, usuário, data efetiva e posição anterior/posterior. Reduções utilizam custo vigente; acréscimos exigem custo informado ou confirmação do custo vigente. Correção de custo é operação própria e auditada, preservando CMV histórico. Não editar nem apagar movimentos confirmados; corrigir por estorno ou novo ajuste.

Carga inicial por comando e interface manual implementadas na Fase 2.

## Uso da Fase 2
1. Abra Produtos e estoque. Cadastre locais, marcas e categorias, conforme necessário.
2. Cadastre produto simples ou kit virtual. SKU é único. A unidade descreve a unidade comercial (UN, KG etc.); mudar unidade/tipo após uso é bloqueado.
3. Use Movimentar estoque: abertura, entrada, saída, ajuste positivo/negativo, transferência, fracionamento, saída de kit ou correção de custo.
4. Para kits, edite a composição antes da primeira saída. São aceitos vários componentes simples; kits aninhados não são aceitos nesta fase.
5. Para fracionamento, informe produto/quantidade de origem e produto/quantidade produzida. Todo o custo consumido passa ao destino, sem custo adicional implícito. A conversão é informada, não inferida do nome.
6. A tela do produto mostra quantidades por local e histórico; custo aparece somente com core.view_costs.

Cada formulário leva um identificador único. Repetir envio retorna a mesma operação; reutilizar o identificador com outros dados é erro. O backend aplica autorização antes de ler ou movimentar dados.

## Datas e estornos
Abertura usa a data de corte e só pode ocorrer antes de qualquer movimento do produto. Quantidade zero preserva o custo de referência sem valor em estoque. Movimentos físicos futuros são bloqueados. Data passada é aceita somente se não preceder movimento já registrado dos produtos envolvidos; correções anteriores devem virar ajuste atual.

Estorno exige ser a última operação ainda não estornada de cada produto. Se houver operações posteriores, estorne-as em ordem inversa ou faça ajuste atual. Um estorno não é estornado novamente. Os componentes e custos originais são recuperados do livro, independentemente da composição atual do kit. Esta política é de estoque; o cancelamento comercial completo será tratado na Fase 3.

## Concorrência e integridade
PostgreSQL: mutex transacional do domínio de estoque (pg_advisory_xact_lock) serializa as escritas curtas, inclusive cadastros e composições. Produtos são travados em ordem de ID antes dos locais/saldos. A opção deliberadamente prioriza integridade para o volume inicial; está documentada no ADR 0007.

Movimentos e operações são imutáveis por modelo e por triggers PostgreSQL contra UPDATE/DELETE. Os saldos são projeções do livro e só são atualizados por serviços. Não há edição transacional livre no admin. Conferir com `python manage.py check_inventory`.

## Carga restrita ao estoque
O comando lê somente A:D da aba ESTOQUE MVET. Não importa a tabela auxiliar repetida nem outras abas. Usa números em cache das fórmulas; ausência de cache bloqueia a linha. Ruído decimal do Excel abaixo de 0,000000001 é normalizado. Custos são arredondados a seis casas, com aviso quando há alteração material de precisão.

```bash
python manage.py import_initial_inventory arquivo.xlsx --actor ID_USUARIO
python manage.py import_initial_inventory arquivo.xlsx --actor ID_USUARIO --merge-duplicates
python manage.py import_initial_inventory arquivo.xlsx --actor ID_USUARIO --merge-duplicates --commit
python manage.py check_inventory
```

Sem --commit, nada é gravado. O usuário deve possuir operate_stock e view_costs. A consolidação de SKU repetido é explícita e só aceita nomes iguais: soma quantidades e pondera os custos pelo valor; quantidade zero não pondera. Custos divergentes com ambas quantidades zeradas são ambíguos e bloqueados. Qualquer erro bloqueia a carga inteira. Repetir o mesmo arquivo não duplica; arquivos diferentes contendo SKUs já cadastrados não sobrescrevem os produtos.

O local padrão é Estoque inicial, pois a planilha não identifica o depósito de cada unidade. Depois, distribua por transferência. Dados reais nunca integram fixtures, commits ou artefatos públicos de CI.

## Integração com vendas (Fase 3)
SALE_OUT baixa os produtos/componentes na confirmação e SALE_RETURN devolve pelo valor original. O retorno recalcula a média corrente; não reescreve snapshots de vendas. Use cancelar na tela de vendas; estorno genérico rejeita essas operações. Produto referenciado em item, inclusive rascunho, é inativado e não excluído; tipo/unidade ficam preservados. Ver docs/SALES.md e ADR 0008.

## Compras e transferências (Fase 4)
PUR_RECEIPT valoriza cada entrada pelo rateio exato de aquisição, no estoque selecionado. PUR_RETURN cancela o recebimento somente se não houver movimentos posteriores nos produtos. Não estornar essas operações pelo estorno genérico: usar a tela de compra. Produto utilizado em item de compra também é inativado, sem exclusão física ou troca de tipo/unidade.
Transferência entre quaisquer estoques ativos continua disponível, inclusive após receber compras; conserva quantidade/valor global e média. Testes cobrem receber no Mercadovet, transferir parte ao Full, bloquear cancelamento indevido e reverter a transferência antes de cancelar a compra.

## Posição inicial por depósito (JSON privado)

`import_inventory_locations arquivo.json --username LOGIN` valida os dados e o banco
sem gravar. Acrescentar `--commit` aplica todos os depósitos numa transação.
Formato: `{"version":1,"date":"2026-09-21","products":[{"sku":"EXEMPLO","name":"Produto exemplo","unit":"UN","balances":[{"location":"Estoque Mercadovet","quantity":"2","cost":"3.50"}]}]}`.
Decimais usam ponto, sem separador de milhar. `note` opcional em cada saldo documenta
correções autorizadas. O arquivo real fica fora do Git.

Um SKU compartilhado é cadastrado uma vez. Cada depósito mantém sua quantidade;
o produto recebe custo médio global ponderado. Não sobrescreve SKUs existentes.
A data da posição não retroage ao corte: ver ADR 0018. Não reconfirmar operações
passadas já refletidas nessa posição. Após a carga, executar `check_inventory`.
A repetição é ignorada inclusive após estorno; nova aplicação exige conciliação.

## MVet 1.5 — regra vigente
A partir da 1.5, custo médio e valor são independentes por depósito (ADR 0019), substituindo as referências históricas acima ao custo global. Product exibe apenas o consolidado. Lista: depósito padrão, botões de alternância, 50 itens/página, SKU numérico, busca numérica exata e totais sem filtros. Exportações seguem o depósito. Estoques inativos continuam compondo os totais. Correção de custo afeta somente o depósito informado.

## Contagem física e navegação
Use Com saldo para listar apenas quantidades positivas do depósito atual; exportações obedecem ao mesmo filtro e os totais do topo permanecem completos. Os valores usam ponto de milhar e vírgula decimal.

Contar / ajustar abre a contagem do produto no depósito selecionado. Informe quantidade física (inclusive zero) e motivo. Confirmação registra ADJUST_IN ou ADJUST_OUT pela diferença na data atual, com custo local. Acréscimos exigem view_costs e custo local de referência; sem referência, use ajuste de acréscimo com custo explícito. Quantidade igual registra conferência na auditoria sem movimento. Saldo não é editado diretamente. Token assinado expira em 24 horas; movimento no produto após abrir a tela bloqueia confirmação. Reenvio idêntico não duplica ajuste nem auditoria; dados diferentes no mesmo token são rejeitados.

Inativar preserva saldo, custos e histórico; produtos inativos continuam compondo totais. Excluir remove somente produto sem qualquer uso; caso contrário, inativa. Reativação pelo cadastro. Ambos exigem remove_products no backend. Voltar em todas as telas autenticadas, com origem interna validada; lista → produto → edição preserva depósito/filtros/página.

## Preço de venda da loja e posição de estoque (ADR 0038)
Markup inicial 35%, editável pelo master em Produtos e estoque → Configurar markup / preços; cada produto pode sobrescrever ou voltar a herdar. Coluna e API usam custo da loja, nunca custo Full. Funcionário sem permissão de custos vê quantidade e preço, sem valores de estoque/markup.

Master: Atualizar posição de estoque → enviar JSON versão 2 → Conferir arquivo → Aplicar conciliação no MVet. Revisar data-base, base completa/parcial, novos SKUs e diferenças. Em base completa, SKUs ausentes são zero na base. Movimentos posteriores são mantidos. Mesmo arquivo não duplica. Finalizar notas antigas da base antes da aplicação. CLI equivalente: `reconcile_inventory arquivo.json --username LOGIN` e, após conferir, `--commit --revision HASH_DA_PREVIA`. Dados reais ficam fora do repositório.

## Transferência de vários produtos (24/10/2026)

Produtos e estoque ou Movimentar estoque → Transferir vários produtos. Informe origem, destino, data e motivo/documento uma vez; busque cada SKU/nome e preencha sua quantidade. Até 200 produtos simples ativos, uma linha por SKU; Excluir retira a linha. Confirmação cria uma única transferência com todos os movimentos e estorno conjunto pelo histórico. Saldo insuficiente ou qualquer item inválido bloqueia o envio inteiro. Validação usa saldo atual sob lock; reenvio idêntico não duplica. Permissões operate_stock e transfer_stock, sem exigir acesso a custos.

## MVet 3.0 — preparação da propriedade empresarial

Saldos, operações, movimentos, cargas iniciais e conciliações identificam a
empresa proprietária (ADR 0078). Histórico pertence à Mercadovet, sem mudar
custos ou snapshots. Restrição temporária impede outras empresas; serviços,
consultas e unicidades por proprietário ainda serão adaptados antes da ativação.

Serviços centrais validam o proprietário e impedem operações/replay no modo
Grupo (ADR 0079). Cálculo local e conferência do livro usam company_id;
ativação secundária depende das etapas restantes, não só destes filtros.

Contagens e importações validam contexto também na prévia e no replay.
Tokens de contagem vinculam empresa e registros de carga preservam proprietário;
compatibilidade temporária com tokens antigos da Mercadovet (ADR 0080).

Compras e vendas passam sua empresa explicitamente aos movimentos/custos;
estorno, recuperação e relocação conferem a empresa do livro de origem
(ADR 0081). Grupo não confirma, recebe, cancela ou reproduz essas operações.

Catálogo/planejamento recebem empresa explicitamente e filtram saldos,
movimentos e compras. Total empresarial deriva de StockBalance. Consulta
secundária continua negada até configuração completa (ADR 0082).

## Política comercial por empresa (MVet 3.0)

CompanyProductPolicy identifica mínimo, markup e preço fixo por empresa/SKU,
sem duplicar produto. Valores atuais copiados para Mercadovet; cadastro e preço
mantêm espelho legado na mesma transação. Catálogo, preço e planejamento usam a
política primária, com compatibilidade para produtos sem política. Agro segue
bloqueada até isolamento completo das telas/serviços (ADR 0083).

Formulários de produto/preço, detalhe e indicação de estoque mínimo leem a
mesma política empresarial usada pelo catálogo. Alertas de estoque mínimo da
Mercadovet usam esse mínimo, preservando o estoque agregado legado enquanto
as demais empresas permanecem bloqueadas. Teste HTTP verifica consistência.

Novos movimentos guardam posição de quantidade/valor do proprietário antes e
depois, além dos snapshots globais legados. Campos novos ficam nulos nos
movimentos históricos; auditoria confere as diferenças nos novos (ADR 0084).

`check_inventory` também detecta movimento sem projeção local mesmo com
quantidade/valor zero e confere a posição empresarial contra o histórico
acumulado por empresa/SKU. Uma diferença antes/depois correta isoladamente
não basta: o ponto inicial precisa corresponder ao livro anterior.

Na execução CLI, a auditoria usa snapshot PostgreSQL REPEATABLE READ/READ ONLY,
sem bloquear escritores. Chamadas embutidas em transação existente conservam
as garantias dessa transação; o chamador deve controlar sua consistência.

### MVet 3.0: aritmética interna por proprietário
A chave de saldo é empresa/SKU/depósito (ADR 0085). Primitivas internas suportam
posições assinadas e médias separadas; comandos públicos continuam restritos à
Mercadovet. Testes A/B/C de livro não equivalem ao fluxo fiscal/financeiro de
fornecimento interempresa, ainda pendente. Product é agregado informativo, não
fonte de CMV empresarial.

Busca JSON, detalhe do produto e resumo de kits consultam apenas saldos e
movimentos da empresa principal. A posição global de Product não determina
quantidade disponível ou custo exibido. O resumo empresarial usa média dos
saldos positivos, ou negativos quando não houver positivos; sem quantidade,
usa a referência local da última movimentação da própria empresa. A saída
continua valorizada pelo depósito escolhido, sem usar essa média informativa.
Histórico de operações, acesso direto ao detalhe/estorno e prévia de contagem
filtram proprietário também no backend. IDs de operações de outra empresa
retornam 404, inclusive em POST.

A migration 0015 acrescenta validação PostgreSQL de proprietário: movimento e
operação, assim como estorno e origem, devem pertencer à mesma empresa. Não
reescreve livro histórico nem altera os gatilhos de imutabilidade (ADR 0086).

Durante a transição, comparação local com o Bling primário filtra saldo, custo
para preço e última movimentação da Mercadovet. Valor de estoque no dashboard e
variâncias de custo na DRE/detalhamento usam o mesmo proprietário. Isso não
habilita conexão Bling secundária nem representa DRE consolidada do grupo.

Regressão concorrente PostgreSQL usa duas conexões/threads recebendo o mesmo SKU
no mesmo depósito para proprietários distintos. Confere custos individuais,
soma física e snapshots pelo auditor após dez transações, com prazo de lock.
É teste das primitivas internas; não habilita recebimento público secundário.

**Grupo → Consultar estoque do grupo (3.0):** selecione o depósito e pesquise o
SKU ou nome. A linha do produto mostra as quantidades assinadas por proprietário,
o custo médio daquele proprietário no depósito (se permitido) e a soma das
quantidades. Exemplo: Mercadovet +10 e Agro −2 resultam em 8 unidades físicas.
Mudar a propriedade para +8/0 mantém o total em 8. Kits virtuais não contam
novamente seus componentes. O filtro padrão mantém posições opostas mesmo
quando a soma é zero. “Todos os produtos físicos” inclui também os sem saldo.
Uma consulta restrita mostra apenas o subtotal autorizado; não há custo médio
do grupo nem escrita no estoque ou no Bling (ADR 0091).

Na exportação individual, a planilha e o PDF de estoque utilizam o mesmo
registro por empresa, SKU e depósito da tela. “Estoque por local” mantém uma
posição própria zerada e não cria uma linha de detalhe se apenas outra empresa
possui o produto no local. O cadastro do SKU continua compartilhado. O valor de
estoque vem da posição contabilizada, sem multiplicar uma média arredondada.

O livro registra o saldo de quantidade do proprietário no depósito imediatamente
antes de cada movimento novo. A conferência `check_inventory` compara esse dado
com o histórico da mesma empresa, SKU e depósito. Para uma saída antiga, a
consulta da venda reconstitui o saldo somando apenas os movimentos anteriores
daquela posição, em ordem de lançamento. Data comercial retroativa e reposição
posterior preservam a quantidade que faltou no momento da saída. Ver ADR 0097.

Os movimentos de estorno e de nova saída de uma venda carregam a referência
ao consumo da linha original. A origem inclui o componente efetivamente
despachado quando o item comercial é um kit. O banco verifica a empresa, a
cadeia de operações, o SKU físico, a quantidade e o custo unitário do movimento.

A venda pode identificar a empresa de origem de parte da quantidade descoberta
mediante referência explícita. Duas declarações concorrentes compartilham o
mesmo limite por saída. A reposição externa e o estorno da declaração são
eventos distintos do livro físico. Consulte o ADR 0099.

## MVet 3.0 — Estoque operacional da Agro (ADR 0191)

Em Estoque → Saldos e preços, selecione o depósito, filtre SKU, unidade,
marca, categoria, tipo ou situação e abra a ficha pelo nome. Os totais
valorizados incluem depósitos e produtos inativos. PDF e Excel usam os
filtros da lista e respeitam a permissão de custos. O preço de referência
pode usar outro depósito da própria empresa.

Use Novo movimento para lançamento avulso e Transferir vários produtos para
remessa entre depósitos do próprio CNPJ. Em Movimentações, filtre por data,
depósito e produto ou motivo. Para corrigir, abra a operação e estorne a
última movimentação elegível. Vendas, compras e fornecimentos são corrigidos
na origem. O custo médio de saída é o do produto no depósito do titular.

O cadastro é compartilhado. Para mudar só o mínimo, use Estoque mínimo da
empresa na ficha. Inativar afeta as duas empresas. A remoção de produtos
utilizados mantém os registros e o saldo. O Grupo não lança movimentos.

## Planejamento da Agro na etapa 10

O SKU no planejamento abre a posição do produto na empresa selecionada.
Reabra o planejamento depois de trocar de empresa. Para cotar, mantenha
os filtros da titular e a seleção dos produtos elegíveis. A cotação não
movimenta estoque nem cria pedido. Ver ADRs 0164 e 0195.

## Relatório de estoque histórico por titular (3.0)

Escolha a empresa ou o Grupo e acesse Estoque → Relatório de estoque. Selecione a data-base e os depósitos, filtros cadastrais e sinais desejados. A consulta usa a data efetiva de cada operação até o dia inclusive. O cadastro aparece como conhecido na emissão e o NCM vem das compras do titular até o corte. O depósito identifica o local físico. A empresa do movimento identifica o proprietário. Depósitos e produtos inativos com histórico participam da apuração. Valores patrimoniais usam seis casas e quantidades usam quatro. Sem quantidade, o custo médio fica em branco.

No Grupo, SKU e SKU por depósito apresentam valor econômico após as eliminações da DRE. As aberturas por empresa preservam os valores escriturados. A diferença aparece no resumo e na aba de eliminações. Por exemplo, R$ 2.055,00 e R$ 1.626,00 menos R$ 15,00 de margem interna dão R$ 3.666,00. O filtro de sinal é aplicado na granularidade escolhida. Para investigar uma regularização, consulte SKU, empresa e depósito com os três sinais. As pendências de documentos são gerais para o período. Não use o resultado para encerramento enquanto houver divergências sem explicação.

A quantidade consolidada é a soma algébrica dos livros. As verificações comparam saldos, contagens registradas, vínculos e pares de transferência. Sem contagem independente, uma diferença física fora dos livros não é detectável. Uma saída negativa requer conferência do custo provisório. Nenhum lançamento é corrigido por este relatório.

Custos, exportação e estoque exigem autorização no escopo consultado. A consulta conjunta exige os dois acessos. O administrador pode salvar a posição recalculada e acessar Posições salvas para reemitir o conteúdo original. O PDF e a planilha incluem todas as linhas filtradas. A versão da origem 2.0 é identificada separadamente em caso de coincidência com versão local.

Em Estoque → Relatório de estoque, a Mercadovet e a MVet Agro consultam cada
uma o seu livro. No menu do Grupo, o atalho do relatório exige consulta de
estoque das duas empresas. Um usuário com acesso parcial ainda pode ver o
subtotal autorizado em Estoque do grupo. O acesso ao relatório, a custos e a
exportações é validado novamente a cada requisição.
