# 0112 — Plano de contas por empresa

O código contábil é único por proprietária. Cada empresa tem sua própria hierarquia. O banco impede a troca de proprietária e exige que a categoria superior, as despesas, os itens de compra e as regras pertençam à empresa correspondente. A manutenção do plano da Agro exige contexto individual e permissão de configuração.

A instalação padrão é explícita e aditiva. Não copia categorias personalizadas, regras, despesas ou transações da Mercadovet. A migração 0009 de Despesas não cria dados. Verificar os bloqueios dos índices e chaves em cópia representativa. Após cadastro de categorias na Agro, a restrição anterior não comporta o novo histórico. Avaliar restauração da cópia anterior em ambiente separado.
