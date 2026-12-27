# 0138 — Captura lógica em laboratório

O ensaio scripts/parity/cdc_lab.py usa duas bases descartáveis em PostgreSQL 16 local. Nunca apontar a conexão para um túnel ou instância operacional. A execução exige PGHOST=127.0.0.1, MVET_SYNTHETIC_CDC=1 e wal_level=logical. O workflow mvet3-cdc prepara um servidor temporário. Nenhuma publicação é instalada no ERP.

O slot lógico exporta o snapshot. Uma conexão de leitura o importa antes de copiar os dados. O destino grava o ponto inicial na mesma transação da cópia. A captura lê pgoutput sem consumir antecipadamente, considera apenas transações completas e avança o slot depois de confirmar dados, diário e checkpoint no destino. Cada tentativa rejeitada por colisão é registrada fora da transação revertida. Uma repetição após interrupção não reaplica o lote confirmado. O ensaio pressupõe um único consumidor.

O catálogo de laboratório aceita somente cliente e título sintéticos com identidade completa. Chave alterada, tabela desconhecida, valor TOAST omitido e mensagem não suportada interrompem o processamento. O identificador original e o titular são preservados em chave composta apenas neste ensaio. O modelo Django real usa identificadores globais e requer uma estratégia por tabela, inclusive sequências, tabelas compartilhadas, vínculos e registros 3.0.

## Critérios pendentes antes da homologação

1. Completar a cobertura funcional da Agro e validar permissões por módulo. Revisar o inventário de campos e relações na origem e no destino a cada alteração de schema.
2. Associar o dump integral ao snapshot exportado, restaurar em destino vazio e validar as migrations históricas e indicadores no mesmo corte. Não copiar as bases de laboratório nem reexecutar operações comerciais.
3. Vincular o checkpoint ao sistema PostgreSQL e banco de origem, bloquear edições conflitantes e validar a semântica de cada domínio. Tratar exclusões, TOAST, mudanças de schema e chaves compartilhadas. Ensaiar reinício de contêineres e recuperação de perda do slot com novo snapshot.
4. Implementar painel e serviço supervisionado, controlar retenção de WAL, atraso, conflitos e falhas. Separar credenciais de cópia, replicação e aplicação. Documentar limites de retenção e recuperação antes de solicitar autorização de infraestrutura.
5. Após autorização, congelar a origem no corte, drenar a fila, conferir indicadores e backups restauráveis e impedir agendamentos duplicados. Depois da primeira gravação exclusiva no destino, retornar ao 2.0 implica reconciliar as diferenças explicitamente. Não há fluxo reverso.

## Recuperação após reinício

O laboratório reinicia o contêiner PostgreSQL entre duas execuções do consumidor. A primeira confirma 1.000 inclusões no destino sem avançar o slot e deixa uma alteração e uma exclusão pendentes. A segunda confirma nova inicialização, compara as linhas e exige 1.002 eventos. As bases são descartadas com o ambiente. O ensaio usa uma tabela sintética e não avalia indisponibilidade prolongada ou retenção máxima de WAL.
