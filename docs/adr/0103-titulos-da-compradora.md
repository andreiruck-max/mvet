# 0103 — Contas a pagar por CNPJ

A chave composta da parcela identifica a empresa devedora. O PostgreSQL aceita no segundo CNPJ obrigações de compra patrimoniais, vinculadas à parcela da própria empresa, com saldo integral e sem conta bancária atribuída. Operações, programações, revisões e despesas devem pertencer à mesma empresa do título vinculado.

No contexto empresarial, a consulta de contas a pagar usa a empresa ativa da sessão e verifica a permissão financeira a cada acesso. O contexto Grupo não seleciona um devedor. O financeiro operacional legado, os alertas e as exportações continuam consultando a empresa principal.

Esta etapa permite testar a estrutura com dados sintéticos. A ativação do segundo CNPJ, a importação e a regularização da NF em que ele é comprador e a baixa por conta bancária própria seguem como etapas distintas. Reverter a migração após registrar títulos secundários exige resolver esses registros antes de restaurar a restrição anterior.
