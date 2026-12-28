# 0161 — Preferências do CRM por empresa

A migração 0007 preserva identificadores e prazos existentes. Cada resultado admite uma regra por empresa e o identificador do limite diário coincide com o da titular. O PostgreSQL impede trocar a titularidade por atualização direta.

Ao abrir as configurações da Agro, o administrador inicializa apenas os padrões estruturais. A distribuição começa pausada com limite zero. Os prazos sugeridos vêm do catálogo do sistema, sem copiar personalizações da Mercadovet. A empresa validada na sessão define o escopo e o formulário confirma essa seleção. O Grupo não configura o CRM. A auditoria de alterações registra a titular.

As carteiras, importações e liberações operacionais da Agro continuam bloqueadas. Antes de habilitá-las, isolar responsáveis, contatos, duplicidades, aprovações, histórico e relatórios. Para retornar ao esquema anterior após criar preferências da Agro, restaurar uma cópia anterior em ambiente isolado. A restrição global antiga não comporta os dois conjuntos e a reversão não apaga dados automaticamente.
