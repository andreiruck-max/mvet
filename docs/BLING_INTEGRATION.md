## Conferência de saídas da MVet Agro

Na fila de vendas, filtre por situação e abra a nota. Se o código externo não estiver vinculado, selecione o item e o respectivo produto ativo. Confira a embalagem. **Vincular código na Agro** guarda o vínculo para as próximas notas da conexão da Agro. A mesma referência externa da Mercadovet permanece independente.

Use **Ignorar nota** para retirar um documento da lista de pendências. Para voltar, filtre por **Ignoradas**, abra a nota e escolha **Reabrir nota**. Ambas as ações registram o motivo. Uma nota com erro volta para conferência do erro. Estas operações não alteram o Bling nem lançam vendas ou estoque. Consulte a ADR 0115.

Agro — Notas normais de fornecedores externos admitem uso e consumo por linha. O destino escolhido no rascunho fica separado dos dados fiscais da origem. Bonificações continuam exclusivas para estoque.

MVet Agro — Para bonificações externas, confira a ausência de cobrança antes de marcar a opção de bonificação. Todas as linhas devem ser compatíveis com essa finalidade. Os valores e vencimentos do Bling permanecem na origem. Nenhuma parcela é enviada ao Financeiro.

MVet Agro — Abra Notas de compra ou Notas de venda no contexto Agro e filtre pelo número. Clique na NF para conferir itens, unidades, preços e parcelas. Consultar novamente exige permissão de busca. Para criar uma compra de estoque da Agro, confira os dados e o depósito antes de clicar em **Criar rascunho na Agro**. A opção exige identificação da compradora no XML. O fornecedor externo precisa estar ativo e os itens devem corresponder a produtos simples ativos com unidade compatível. Se faltar correspondência, selecione o produto em **Vincular nesta nota** antes de criar o rascunho. Confira cada linha. O vínculo vale apenas para essa nota e fica bloqueado ao salvar. Reconsulte se o XML estiver ausente. Uma divergência posterior gera aviso e preserva o rascunho aprovado. Para editar o rascunho, abra a nota, ajuste o depósito, a conta prevista, o frete externo, as observações ou as parcelas e clique em **Salvar rascunho da Agro**. A edição fica bloqueada quando a nota diverge da versão importada. Após salvar, confirme para gerar os títulos da Agro. Registre o recebimento integral na nota confirmada quando os produtos chegarem. O cancelamento interno é uma ação explícita na conferência, mesmo quando uma nova consulta indica divergência. A compra conserva o vínculo original.

Com duas abas abertas, a troca de empresa invalida os formulários Bling da empresa anterior. Confira a empresa selecionada e recarregue a página para retomar a consulta. A página já enviada pode terminar na empresa de origem. O próximo lote será bloqueado se a sessão estiver em outra empresa.

MVet 3.0 — Cada empresa possui autorização e agenda próprias. Na Agro, selecione a empresa antes de consultar as notas de compra ou venda. A busca repetida mantém um registro por conexão e ID externo. A consulta não confirma a operação comercial. Homologação real pendente.

11/11/2026 — Extrato Bling salvo por conta, vínculo explícito e saldo inicial opcional; atualização em segundo plano ao abrir, importação manual por período, comparação líquida diária/por período e diferença de saldos com cobertura validada. Histórico preservado em falhas/exclusões; sem lançamentos automáticos no financeiro. ADR 0057. Preparado fora da main; homologação real pendente.

10/11/2026 — Busca automática de notas Bling: serviço Docker separado, intervalos independentes de vendas/compras, janela de emissão configurável, retomada por página, estado/heartbeat e configuração exclusiva master. Desativada por padrão; não confirma notas nem movimenta estoque/financeiro. Busca manual preservada. ADR 0056.

# Bling — avaliação de integração

Consulta pública em 18/09/2026. **Avaliação e escopo: importação assistida de NF implementada; conexão real ainda não ativada/homologada.** Não foram solicitadas credenciais nem realizadas chamadas autenticadas na conta da empresa. Contratos e exemplos foram examinados na [referência oficial interativa](https://developer.bling.com.br/referencia), que publica seu OpenAPI. Exemplos não garantem preenchimento dos campos na conta Mercadovet.

## Decisão de produto: importação assistida e independente

Atualização 07/10/2026 (ADR 0026): na venda, unidade externa não bloqueia vínculo nem confirmação. Seleciona-se o item da nota e o produto MVet; a quantidade externa é mantida na unidade local. A confirmação da venda substitui o checkbox de finalidade ausente, com aviso e auditoria; bloqueios explícitos de finalidade/CFOP permanecem. Esta decisão substitui exigências anteriores de unidade coincidente e declaração separada neste documento e no ADR 0017.

O Bling fornece dados para facilitar o preenchimento. O MVet mantém seu próprio estoque, custo médio, CMV, deduções e resultados. Não há sincronização bidirecional nem dependência do Bling para continuar os lançamentos manuais. Decisão detalhada no [ADR 0015](adr/0015-bling-independent-import.md).

A interface prevista é uma área separada **Notas do Bling para conferir**, com estados pendente, em conferência, importada, ignorada e com erro. A situação fiscal recebida do Bling é um campo separado do estado da importação e do status da venda MVet. A consulta não confirma vendas.

O custo médio, custo unitário, CMV ou lucro informados pelo Bling **nunca alimentam o custo da venda ou sobrescrevem o estoque do MVet**. Na confirmação local, os serviços do MVet calculam o CMV com seu próprio custo médio e gravam o snapshot. Valores mostrados na prévia são indicativos: estoque e custo devem ser revalidados na transação de confirmação. Isso não autoriza reconstruir custo histórico de notas antigas com o custo atual.

Após a importação, uma nova consulta não sobrescreve deduções manuais, canal, local de estoque nem snapshots. Divergências externas ficam registradas para conferência.

## Recursos confirmados e aplicação proposta

| Informação | Recurso observado | Aplicação no MVet |
|---|---|---|
| Notas fiscais | GET `/nfe` e `/nfe/{idNotaFiscal}` | Buscar notas e preparar venda para conferência |
| Número, série, data, chave | `numero`, `serie`, `dataEmissao`, `chaveAcesso` | Referência fiscal e detecção de duplicidade |
| Produtos da NF | `itens[].codigo`, descrição, quantidade, unidade e valores | Vincular por SKU, validar unidade/kit e preencher itens |
| Origem comercial | `loja.id`, `numeroPedidoLoja` | Sugerir canal mediante vínculo explícito; permitir conferência |
| Documentos | XML e links de DANFE/PDF no detalhe | Referência para conferência; não emissão fiscal pelo MVet |
| Contas financeiras | GET `/contas-contabeis` e detalhe por ID | Relacionar conta externa à conta MVet |
| Caixa e bancos | GET `/caixas`, detalhe por ID | Movimentos, conta, data, valor, débito/crédito e origem |
| Catálogos adicionais | Grupos Produtos, Depósitos, Estoques, Contatos, Pedidos, Contas a Pagar/Receber | Próximos contratos a homologar, não prometer equivalência de todos os campos |

A tabela resume nomes de campos e recursos observados na referência; não replica payloads, dados reais ou credenciais. Outros detalhes do contrato precisam de homologação específica antes de implementação.

## Fluxo prioritário: NF → venda em revisão

1. Consulta paginada por período explícito, seguida do detalhe da nota.
2. Guardar em área de importação com ID externo, empresa, chave e versão/hash. Vincular eventual pedido à mesma venda: pedido e NF não são duas receitas.
3. Admitir somente documentos compatíveis com venda autorizada. Notas de entrada, devolução, transferência, remessa, complementares ou canceladas não viram vendas normais automaticamente; validar tipo, finalidade e situação.
4. Relacionar SKU exato e vínculo persistente de produto externo. SKU inexistente, duplicado, vazio ou unidade divergente bloqueiam a confirmação; não criar produto/custo silenciosamente. Kits e fracionamentos exigem composição/unidade compatível. Quando o código externo não for o SKU interno, permitir um vínculo explícito aprovado pelo operador; não associar automaticamente por semelhança de nome.
5. Preencher NF/série/data/itens e propor valores. Valor da nota não deve ser equiparado sem reconciliação a valor dos produtos: frete, descontos e tributos podem estar incluídos. Conferir totais com pedido/XML quando necessário.
6. Sugerir canal por `loja.id` mapeado; usuário confirma ou altera. Estoque padrão físico continua selecionável, inclusive Full. Canal Mercado Livre sozinho não identifica se a venda é Full.
7. Operador informa/confere deduções: frete efetivamente pago, taxa do canal, MDR, antecipação, DIFAL, comissão e outros. Campo ausente é **não informado**, não zero confirmado. Imposto fiscal do item não substitui automaticamente a regra gerencial do Simples.
8. Só confirmar após completar pendências; usar os serviços existentes para CMV histórico, baixa de estoque e recebível. Prévia não movimenta estoque nem caixa.

Resultado esperado: normalmente não redigitar número, SKU e quantidades; preencher/conferir deduções e canal. Não é promessa de importar qualquer NF sem exceções. Impedir duplicação também contra vendas lançadas manualmente (NF/série/emitente e chave, além de ID externo).

## Cancelamentos e reconsultas

- Cancelar uma venda no MVet executa somente as reversões locais previstas pelos serviços de vendas/financeiro. Não envia cancelamento ao Bling, não altera a NF externa e não depende da disponibilidade do Bling.
- A interface deve informar claramente que o cancelamento é local e que a situação da nota no Bling permanece independente.
- Cancelamento ou alteração detectados no Bling geram uma divergência para análise humana. Não cancelam, estornam nem apagam automaticamente a venda no MVet.
- Preservar o vínculo de origem mesmo quando a venda local for cancelada ou a nota for ignorada. Reconsultar a mesma NF não cria outra venda, não reativa a cancelada e não refaz a baixa de estoque.
- Reabrir uma conferência ignorada exige ação explícita e auditada. Uma venda cancelada não pode ser reativada pela integração; qualquer correção segue as regras locais e a verificação de duplicidade.
- Preservar corte de 15/09/2026. Nota antiga não autoriza reconstruir CMV histórico com custo atual.

## Saldos bancários: limite e desenho correto

O detalhe público de conta financeira examinado apresenta identificação, descrição, tipo e integração, **não um saldo diário pronto**. `/caixas` lista movimentos filtráveis por conta e datas, incluindo situação de conciliação e registros excluídos. Não foi confirmado endpoint que entregue saldo bancário efetivo de todas as instituições. Não inventar `/contas-financeiras/saldos`.

É viável projetar rotina diária de consulta de movimentos do Bling e derivar posição: saldo inicial conciliado + créditos − débitos. Isso será saldo **segundo os registros do Bling**, não confirmação direta do banco. Lacunas, lançamentos retroativos/excluídos, transferências e retenções precisam ser conciliados. Saldo inicial não pode ser recriado diariamente.

Lançamentos financeiros importados também passam por conferência própria; consultar o Bling não liquida automaticamente títulos do MVet. Manter no MVet separadamente: saldo do livro próprio; posição externa, fonte e instante da consulta; divergência e estado de conciliação. Diferença não gera receita, despesa ou ajuste automático. Movimentos externos de pagamentos já existentes devem ser vinculados, não duplicados. Transferências exigem identificar ambas as pernas; falta de correspondência fica pendente.

Para saldo disponível real, limites, bloqueios, aplicações e valores a liberar, avaliar API bancária/Open Finance ou extrato bancário apropriado. O escopo do Bling por si só não garante esses dados. Homologar uma conta por vez e não chamar saldo contábil de saldo disponível.

## Arquitetura e segurança propostas

Adaptador separado em integrations; estágios de consulta, validação, prévia, aprovação e aplicação pelos serviços de domínio. Unicidade por conexão/empresa + recurso + ID externo, incluindo eventos. Não usar nome do banco/canal como identificador estável. Não registrar tokens nem documentos completos em logs ou GitHub público.

Para rede interna, priorizar polling de saída no servidor da empresa. O servidor precisa permanecer ligado e conectado; mostrar última execução, falhas e defasagem, sem fingir dados atualizados. Webhooks exigiriam receptor alcançável pelo Bling e desenho adicional de segurança; não abrir o ERP ou PostgreSQL à internet para recebê-los.

OAuth2 com escopos mínimos, redirect validado e `state`, segredos locais protegidos e refresh serializado. Alterações de escopos podem exigir nova autorização. [Cadastro e autorização de aplicativos](https://developer.bling.com.br/aplicativos).

Adotar JWT, `enable-jwt: 1` na emissão/renovação e requisições autenticadas, armazenamento de token sem limite curto e Bearer. Tokens opacos estão descontinuados; a página não fixa data de bloqueio. [Guia JWT](https://developer.bling.com.br/migracao-jwt).

Limites por conta: 3 requisições/segundo, 120 mil/dia; filtros temporais de GET não devem exceder um ano. Tratar 429 com espera progressiva e jitter, respeitar outras integrações e não renovar token em paralelo: `/oauth/token` tem limite próprio por IP. [Limites oficiais](https://developer.bling.com.br/limites).

Webhooks, se adotados: validar HMAC SHA256 do corpo original, empresa e evento; persistir antes de responder 2xx em até 5 segundos, tratar repetição e desordem. As retentativas podem durar três dias e falha persistente desabilita a configuração. Estoque físico e virtual/reservado são distintos. [Webhooks oficiais](https://developer.bling.com.br/webhooks).

## Autorizações para a futura integração

Separar: administrar conexão (master), consultar prévia comercial, mapear SKU/canal/depósito, completar deduções, aprovar lote comercial, consultar prévia financeira, conciliar movimentos, aprovar efeitos financeiros, consultar falhas e reprocessar. Cada aprovação também exige autorização da operação de destino. Credenciais e payloads financeiros não ficam visíveis a vendedor. Essas capacidades são especificação futura: não exibir permissões fictícias antes de haver endpoints correspondentes.

## Critérios de homologação antes de ativar

- Aplicativo autorizado pela empresa com leitura mínima; confirmar plano/escopos disponíveis. Nunca enviar secret/token no chat.
- Amostras privadas de venda normal, Full, kit, desconto, frete, cancelamento e NF sem SKU.
- Reexecução do mesmo lote, pedido + NF e NF previamente manual não duplicam estoque, receita ou recebível.
- Comparação com notas, vendas e bancos em período fechado; dados faltantes ficam pendentes.
- Simular falha de rede, paginação incompleta, 401/429, token revogado e alteração retroativa.
- Estoque externo inicialmente somente comparação; não conciliar baixas importadas com ajustes automáticos de saldo simultâneos.
- Piloto somente leitura, depois aprovação assistida de vendas, depois conciliação financeira. Escrita no Bling não faz parte da integração definida; qualquer proposta futura exige nova decisão explícita.

## Aceite específico da independência

Na implementação, testes devem demonstrar:
- Custo incorreto recebido do Bling não afeta o CMV calculado pelo MVet.
- Nota pendente não altera estoque, caixa ou resultado confirmado.
- Confirmação usa o custo local vigente na operação, sem alterar snapshots anteriores.
- Cancelamento local não realiza chamadas de alteração ao Bling.
- Reconsulta após cancelamento local não duplica nem reativa a venda.
- Alteração/cancelamento externo gera divergência, preservando a operação local até decisão autorizada.
- Deduções, canal e estoque escolhidos pelo usuário não são sobrescritos por nova consulta.
- Código externo sem vínculo inequívoco bloqueia a confirmação.
- Operações manuais continuam disponíveis quando a integração estiver indisponível.

A fila de NF, adaptador de leitura, OAuth e testes sintéticos foram implementados. Consulte [BLING_SETUP.md](BLING_SETUP.md) para operação e limites concretos. Homologação com a conta real permanece pendente; conciliação financeira, webhooks e outras propostas deste estudo continuam futuras.

- Correção UN/UNID: abreviações equivalentes no SKU automático e vínculo manual, sem conversão de quantidade, alteração do documento recebido ou de históricos.

## Atualização de 25/09/2026 — ADR 0022
Novas vendas não geram contas a receber; títulos anteriores e liquidações são preservados. Compras/despesas continuam gerando contas a pagar. Bling: topo compacto, atalho ao relatório, sugestões Full/demais lojas configuradas em Conexão Bling, valores monetários com duas casas e zeros iniciais, frete recebido e pago sugeridos iguais ao valor da nota e editáveis. Desconto manual em zero quando não fornecido pelo contrato. Confirmação pelo botão, sem caixa genérica; finalidade ausente ainda exige declaração. Imposto pela regra tributária, sem campos manuais na conferência.

## Notas de compra — 28/09/2026
Fila própria em Compras → Importar notas do Bling. Usa a conexão existente e somente leitura NF-e tipo=0, registradas/autorizadas; canceladas servem para divergência. Pré-preenche preço de aquisição, frete e parcelas documentados, sem custo médio externo. Conferência gera rascunho; confirmação, recebimento físico e pagamentos são ações locais separadas. Leia ADR 0023 para identidade, permissões e reconciliação.

## Compras Bling — unidade local e rejeição (29/09/2026)
Unidade cadastrada no MVet prevalece; quantidade e preço da nota mantidos sem conversão. Rejeitar nota retira documentos sem compra vinculada das pendências; filtro Rejeitadas permite reabrir. Reconsulta preserva rejeição. Compras existentes seguem cancelamento próprio. Ver ADR 0024.
## Pacote de conferência por série — ADR 0029
Fila de venda exibe série/número em ordem crescente, valor fiscal e nome do cliente, sem criar cadastro. Filtro por série também restringe seleção em massa; nome antigo aparece após nova consulta ao Bling. Mudança somente de nome não sinaliza divergência comercial. Regra tributária sugerida pela vigência na data da nota; continua editável. Confirmação permite saldo negativo com custo local conhecido, sem importar custos do Bling. Pacote separado da instalação até OK do usuário.

## Desconto fiscal via XML
O detalhe JSON pode omitir descontos. Quando disponibiliza XML HTTPS do Bling, a consulta valida chave, total e itens antes de extrair vDesc. Venda recebe o total uma única vez; compra recebe descontos por item e somente o residual no desconto geral. Download limitado, sem credenciais OAuth nem redirecionamentos; XML/URL não são persistidos. Falha de download ou validação do XML não interrompe a consulta/importação: o desconto fica sem pré-preenchimento e a tela orienta a conferência manual. As validações do JSON fiscal e a confirmação local continuam obrigatórias. Sem XML, informar manualmente; nunca inferir desconto pela diferença de totais. Reconsultar notas pendentes após atualizar. Vendas confirmadas e escolhas locais não são reescritas.

A fila de vendas transporta o endereço filtrado para a conferência e ações POST. Voltar às notas preserva série, situação, pesquisa e paginação; destinos externos são rejeitados pelo validador de navegação.

## Conferência e extrato — ADR 0058

Clique no número da nota de venda/compra para conferir em pop-up mantendo a lista e filtros. Informações principais aparecem primeiro. Compra importada permite escolher conta bancária prevista, aplicada aos títulos na confirmação; não movimenta caixa nem habilita baixa automática. Rascunho e confirmação continuam etapas explícitas.

Extrato aceita débito com sinal negativo e datas ISO com horário sem inverter ou converter a data. Falha identifica campo e página; histórico anterior só é substituído após consulta completa válida. A causa específica de um retorno real deve ser conferida com o campo indicado, sem desativar as validações de conta/período.

## Identidade empresarial no laboratório 3.0
A conexão possui titularidade OneToOne com Company (ADR 0072). O singleton e o
bloqueio à empresa secundária permanecem até contextualização completa do adaptador,
OAuth e workers. A migration preserva tokens cifrados e não realiza comunicação externa.

## Localizar e reprocessar uma compra

Em Notas de compra do Bling, abra **Localizar uma NF específica**. Use um dos seguintes critérios.

- Número com série opcional. A consulta conserva os zeros informados. Se o Bling devolver lista vazia, tenta a forma numérica e as representações de seis e nove dígitos.
- ID Bling. O sistema lê diretamente o detalhe da entrada.
- Chave de acesso com 44 dígitos. A busca usa número e série extraídos da chave e só aceita o detalhe com a mesma chave completa.

A busca específica independe do período e da situação. A conferência continua obrigatória. Na lista local, o filtro de situação continua valendo. Se já criou um rascunho, selecione Importadas ou Todas.

Ao concluir a consulta, abra **Ver notas consultadas e pendências**. Uma falha de validação individual não bloqueia a próxima NF. A pendência identifica o documento, o fornecedor e, para preços e quantidades inválidos, a linha, o SKU quando disponível e o campo. Corrija a origem e clique em **Reprocessar nota**. O sistema consulta só aquele ID, atualiza a mesma pendência se a falha persistir e a remove ao validar. Chaves associadas a outro ID permanecem bloqueadas. Erros de comunicação ou de autenticação ainda interrompem o lote.

Falhas anteriores à atualização sem registro local podem ser consultadas diretamente pelo ID. A migração cria uma fila vazia e preserva as compras existentes.

## Conferência bancária por CNPJ

Na empresa MVet Agro, abra **Financeiro → Contas bancárias → Conferir com Bling**. O master vincula a conta local à conta do catálogo da conexão da Agro. Confira a data inicial e, se conhecido, o saldo do Bling antes dos movimentos daquele dia. Sem saldo inicial, o relatório continua mostrando os movimentos e deixa a comparação de saldos em aberto.

Quem possui consulta financeira pode consultar o histórico salvo. A atualização exige também permissão para consultar o Bling. Ao abrir o extrato vinculado, o sistema solicita a atualização em segundo plano. Use **Atualizar período no Bling** para rever lançamentos antigos. O processamento depende do worker e das permissões de leitura da conexão.

Confira o líquido de cada dia e a diferença de saldos. Totais iguais podem esconder divergências entre lançamentos. Investigue pelos identificadores e horários antes de corrigir a origem. Nenhum pagamento, ajuste ou baixa é criado pela consulta.

## Conferência bancária automática — 26/12/2026

O serviço Docker bling-worker verifica a fila de contas a cada minuto e inicia a atualização quando a cobertura de hoje tem 60 minutos, falta uma data ou mudou o dia. Funciona com o navegador fechado. O vínculo deve ter responsável ativo com acesso ao Financeiro e ao Bling. A opção de abertura do extrato é independente do ciclo horário. Para conferir o serviço, use `docker compose ps bling-worker`. Sem sinal recente, confira a conexão e os logs do serviço.

Financeiro → Atualizar todas as contas Bling solicita nova leitura, reutilizando consultas em andamento ou concluídas no último minuto. As telas consultam o estado local, sem fazer chamadas diretas ao Bling. A consulta de período no extrato continua disponível para alterações retroativas em dias já cobertos. A busca automática cobre lacunas desde a data inicial em janelas de até 366 dias, com sobreposição de um dia. Um dia sem lançamentos também recebe marca de cobertura após a paginação completa.

O saldo Bling usa a abertura informada mais os movimentos publicados. Diferença positiva significa saldo MVet maior. A marca verde exige cobertura contínua, abertura e consulta de hoje com menos de uma hora. Igualdade anterior aparece separadamente. Uma consulta histórica bem-sucedida não renova a cobertura de hoje. Saldo conferido não comprova conciliação individual. As telas distinguem fila, histórico incompleto, falha e divergência. Valores de títulos, despesas, caixa e saldos de abertura não são ajustados pela consulta.

Mercado Pago e carteiras de maior volume entram primeiro na fila. O processamento alterna páginas, respeita o intervalo do cliente Bling e pausa as consultas bancárias da mesma conexão em HTTP 429 por pelo menos cinco minutos, considerando Retry-After em segundos. Três falhas consecutivas na página encerram a tentativa. O ciclo horário tenta novamente. A publicação em lotes é atômica e mantém o último extrato válido durante falhas.

## Cópia histórica do MVet 3.0

No ensaio, a conexão mantém sua identidade para preservar os vínculos da Mercadovet.
A autorização não acompanha a identidade. O cache é descartável e consultas
incompletas bloqueiam a preparação. O histórico publicado de conferência permanece
separado das páginas temporárias. Ver ADR 0175.

## MVet 3.0 · revisão por empresa (ADR 0193)

1. Selecione o CNPJ antes de abrir a conexão. Cada empresa tem aplicativo,
   autorização, fila e agendamento próprios. A Agro recusa credenciais de
   aplicativo coincidentes com as da Mercadovet. Confirme o emitente ativo.
2. Em Conexão Bling, configure a identificação numérica da loja Full e as
   sugestões de canal e depósito para Full e para demais lojas. A última
   opção também atende notas sem loja. Revise o canal efetivo em cada venda.
3. Na fila, confira as consultas recentes, os erros e as notas pendentes.
   Selecione notas, página ou filtro. Revise a ação, a quantidade e o motivo.
   Aplique a prévia em até uma hora. Em caso de conflito, recarregue a fila.
4. Para corrigir uma sugestão, edite apenas os campos desejados. Salve
   novamente a preparação da venda alterada. Confira categoria e competência
   de cada item de consumo. Confirme a bonificação individualmente.
5. Notas vinculadas não voltam para o lote. Uma reconsulta pode indicar
   divergência sem recriar o lançamento. Use o fluxo próprio de estorno
   ou cancelamento quando houver uma operação já registrada.

Em laboratório, manter BLING_NETWORK_ENABLED=0, sem segredos reais ou
tarefas operacionais. Não iniciar buscas simultâneas reais da Mercadovet
no 2.0 e no 3.0 durante a transição. O Grupo consulta o estado das contas.
Uma igualdade de saldos não autoriza combinar movimentos pelo valor.
