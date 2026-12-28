# 0156 — Leitura periódica no laboratório de transição

O leitor em scripts/parity/worker.py recebe o nome da origem descartável, o slot já criado e um sinal de parada. Exige a proteção de laboratório, origem PostgreSQL local com nome sintético, destino de teste e checkpoint inicial. Não cria publicações, slots ou agendamentos do sistema operacional.

Cada ciclo bloqueia a linha da transição sem esperar por outro leitor. Valida o banco, o plugin e a posição do slot. Uma posição de origem à frente da posição gravada bloqueia a aplicação. A confirmação de leitura ocorre depois do commit do destino. Se a confirmação falhar, a próxima conexão ignora os eventos já gravados e repete a confirmação.

O intervalo padrão de ensaio é cinco segundos, reduzido para 100 milissegundos enquanto houver eventos pendentes. O sinal de parada interrompe a espera entre lotes. Uma falha de conexão antes da gravação gera ocorrência e aguarda reprocessamento pelo administrador. Conflitos também exigem intervenção. O leitor respeita solicitações de encerramento e não autoriza a virada.

DurableTaxFeed exercita o laço com a publicação fiscal sintética, duas transações, falha antes da gravação, reprocessamento, perda da confirmação após commit e encerramento. O modo completo usa os contratos já implementados. Ainda faltam o ensaio contínuo de todos os domínios em conjunto, a supervisão do processo e a validação de carga. Não instalar como serviço de produção.
