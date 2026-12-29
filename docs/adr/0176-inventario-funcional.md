# 0176 — Inventário funcional por contexto

29/12/2026. O inventário de tabelas da transição não mede paridade de operações.
A matriz versionada MVET_3_0_ROTAS.csv cobre cada entrada de URL da origem,
incluindo o ponto de entrada do admin. O identificador usa o nome da rota.
Ausente na coluna Agro significa que a rota original é bloqueada e ainda não
há alternativa mapeada. Uma ação pode existir em outra tela ou em um serviço.
Uma rota alternativa indica cobertura parcial a conferir. Uma rota comum
indica passagem pelo controle de contexto para administrador. A permissão
final, a execução da view e o comportamento econômico exigem testes específicos.
No Grupo, avaliar apenas consultas gerenciais, sem replicar gravações.

O teste ContextMatrixTests exercita o middleware para cada rota nomeada, com
escopo resolvido e permissão de CRM simulados. As referências nominais no CSV
são pistas de teste. Não provam cobertura. A origem nunca é importada pelo
inventário. Os testes do caminho de migração continuam independentes.

O fluxo Historical migration gera o artefato matriz-funcional no trabalho da main
auditada. Inclui a auditoria Git e functional.csv. O CSV amplia as rotas com
definições Python, campos, vínculos, operações de auditoria, restrições SQL,
templates, controles, interações e processos. Um item técnico não representa
necessariamente uma funcionalidade. O código do item deriva de arquivo, tipo,
nome e ocorrência. Renomeações exigem revisar o vínculo. O inventário estático
não expande HTML gerado em execução, chamadas indiretas ou condições de negócio.
Titular fixo inclui parâmetros com valor padrão e não indica erro por si só.

Para atualizar, executar no 3.0 com uma cópia local da main auditada em ../source.

    python scripts/parity/functional.py ../source /tmp/functional.csv
    python scripts/parity/functional.py ../source /tmp/functional.csv --check

Revisar as diferenças, atualizar o mapeamento de contextos e registrar a
evidência por operação e contexto em parity_evidence.csv. O relatório completo
aplica essas anotações e rejeita evidências órfãs, duplicadas ou incompletas.
A revisão manual continua obrigatória para classificar a equivalência.
