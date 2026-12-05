# 0104 — Ativação explícita da MVet Agro no laboratório

O master pode ativar e desativar o cadastro de ID 2 a partir do contexto Mercadovet após cadastrar o CNPJ. Salvar os dados da empresa e aplicar a migração preservam seu estado. O PostgreSQL continua exigindo que os demais cadastros secundários estejam inativos. Uma transação registra a mudança de situação e sua revisão na auditoria. O mesmo bloqueio usado pela regularização do fornecimento serializa essa operação com a ativação.

A empresa ativa aparece no seletor dos usuários com vínculo válido, na consulta de parcelas autorizada e nas consultas de grupo conforme as permissões. A Agro também pode figurar como fornecedora em regularizações solicitadas pela principal. Os módulos operacionais legados continuam restritos à Mercadovet. Desativar impede novas consultas no contexto da Agro e conserva o histórico. Antes de reverter a migração, desative a Agro pelo cadastro.
