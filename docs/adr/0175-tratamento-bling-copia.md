# 0175 — Tratamento das três tabelas Bling fora da publicação

29/12/2026. Decisão para o ensaio com cópia sintética PostgreSQL anterior às
migrations do MVet 3.0. A origem operacional permanece intocada.

| Tabela | Decisão na cópia | Durante a captura |
| --- | --- | --- |
| integrations_blingconnection | Manter ID, emissor e datas de consulta e sincronização. Esvaziar tokens e expiração. A migration atribui a identidade à Mercadovet. | Nunca publicar. Autorização futura por CNPJ, sem reuso do segredo. |
| integrations_blingcomparisoncache | Descartar a última página por usuário. | Não replicar. Recriar somente em consulta autorizada. |
| integrations_blingbankstaging | Descartar apenas páginas de execução falha encerrada. Preservar execução e histórico publicado. | Não replicar respostas parciais. Aguardar publicação dos dias e lançamentos definitivos. |

Bloquear a preparação com fila ativa, término ausente, situação desconhecida ou
páginas sem execução falha encerrada. Aguardar a resolução na origem e obter nova
cópia consistente. Não forçar a conclusão de uma execução na cópia. Antes do corte,
conferir novamente a inexistência de consultas ativas e o histórico publicado.

O ensaio exige rede Bling bloqueada, banco local test_mvet_history e colunas do
esquema original. Usa bloqueios de tabela sem espera e uma transação. Testa recusa,
repetição e preservação dos vínculos. Gera a referência de integridade depois do
tratamento e verifica o resultado das migrations. A rotina recusa o esquema
multiempresa. Não executá-la no banco real, nem ligar o laboratório ao Bling.

O inventário exige classificação única e falha se houver pendência ou divergência
de colunas. As três exceções são proibidas na publicação, inclusive vazias.
A contagem de 79 tabelas classificadas não valida o corte nem o uso operacional
dos arquivos históricos. A cópia de segurança original deve permanecer íntegra.
