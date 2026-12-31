# 0193 — Conferência do Bling por empresa

Decisão de 30/12/2026. Etapa 8, PR #289 sobre develop/mvet-3.0.
Complementa as ADRs 0025, 0121 e 0135. Referência do 2.0 em
1f5bdaacc3941f3f66323458bb2a3999cedca4dd.

## Autoridade e prévia

A empresa da sessão determina a conexão. O POST exige um único marcador
compatível quando o contexto está habilitado. A seleção assinada contém
usuário, empresa, fila e revisões das notas. Vale por uma hora. A prévia
assina também o resumo da seleção, ação, motivo e alterações normalizadas.
Revalidar permissões, opções ativas e empresa antes de gravar. O Grupo
apenas lê indicadores bancários das empresas autorizadas.

O serviço bloqueia o domínio e as notas por ordem de chave. Se uma nota
sumir, mudar ou já tiver vínculo, todo o lote é recusado. A prévia mostra
até cem documentos, mas a contagem e a validação cobrem a seleção completa
de até cinco mil notas. A decisão local mantém a data da consulta. A auditoria
registra o estado anterior, a decisão, o responsável e o motivo por documento.

## Preenchimento e confirmação

A regra de loja Full e demais lojas é independente por empresa. A migration
integrations.0020 mantém a chave 1 da Mercadovet e admite a chave 2 da Agro.
As duas referências de canal têm chaves estrangeiras compostas por empresa
e canal no PostgreSQL. Os locais físicos continuam compartilhados e o saldo
permanece por titular. Não há cópia de opções, tokens ou históricos entre CNPJs.
A reversão exige ausência de configuração da Agro. Se houver dados, preservar
a base e testar a restauração de uma cópia anterior em ambiente isolado.

Na venda da Agro, a edição em lote altera sugestões de canal e depósito.
Uma preparação existente preserva os demais campos e exige nova gravação
individual antes da confirmação. Se a NF mudar, revisar os valores atualizados.
O frete fiscal sugere frete recebido e pago editáveis. A confirmação revalida
produtos, regras tributárias e valores. Comissões seguem a regra do canal
da Agro ou a escolha explícita já implementada.

Na compra, sugerir depósito, tipo e destino. Uso e consumo na Agro exige
permissão de despesas e categoria analítica do titular. Uma bonificação
exige CFOP compatível, estoque e confirmação expressa na nota. O operador
pode rejeitar ou reabrir uma nota sem compra vinculada com motivo e revisão.
Nenhuma dessas ações em lote aprova, liquida, baixa estoque ou escreve no Bling.

## Verificação

A suíte de integrações simula as respostas do Bling. Os testes cobrem
renovação e revogação local, duplicidade de identificadores, seleção em
outra aba, revisão vencida, repetição, compra sem estoque e permissões.
Bancos mantêm as filas independentes e os mecanismos dos PRs #151, #224
e #226. Saldo igual não comprova a conciliação dos lançamentos.
Homologação com dados operacionais e ativação de credenciais, agenda ou
captura real permanecem condicionadas a autorização específica.
