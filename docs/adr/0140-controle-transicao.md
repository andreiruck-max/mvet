# 0140 — Controle da transição na Mercadovet

Configurações → Migração e sincronização exige superusuário, contexto multiempresa e Mercadovet. A migration cria apenas tabelas vazias no destino. Não inserir credenciais em source_database, somente o nome lógico. Ausência de registro significa serviço não configurado. Um sinal com mais de dois minutos não comprova atividade.

O painel enfileira uma solicitação confirmada por vez. process_request bloqueia a linha e exige um consumidor que aplique o lote na mesma conexão Django e só reconheça a origem após commit. TransitionFailure desfaz o lote e registra categoria e posição, sem dados comerciais. Outros erros deixam o pedido pendente para recuperação. Não há consumidor operacional ligado. Faltam contrato por tabela, proteção das linhas, autorização de infraestrutura e conferência integral. Não configurar em produção.

## Corte e recuperação

Somente após autorização, bloquear novas operações na origem e no destino, drenar, comparar no mesmo ponto, registrar o resultado e verificar a restauração dos backups finais de ambos em isolamento. A função final_gate deve confirmar autorização específica, bloqueio da origem, ponto final e backups verificados. O pedido do painel é insuficiente para liberar o corte. Se a posição mudar, suspender o corte e reconciliar de novo. Encerrar o consumidor e liberar o slot somente com autorização da infraestrutura. Desabilitar agendamentos do 2.0 antes de habilitar os do 3.0. Preservar 2.0 em leitura.

Antes de novas gravações oficiais no destino, uma falha exige manter 2.0 oficial e recuperar a cópia e o checkpoint compatíveis com o WAL retido. Se faltar WAL, refazer snapshot isolado preservando os dados exclusivos do destino. Após novas operações no 3.0, reabrir 2.0 perderia essas gravações. Congelar operações, preservar evidências, restaurar o 3.0 e reconciliar diferenças sob autorização. Não existe replicação reversa.
