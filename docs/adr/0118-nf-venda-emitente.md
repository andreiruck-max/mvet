# 0118 — Identidade da NF de venda por emitente

Empresas distintas podem usar a mesma numeração e série. A validação do formulário e o índice parcial do PostgreSQL consideram a empresa do documento. O usuário não escolhe o emitente pelo formulário. Conservar a normalização de zeros, a reserva da numeração após cancelamento e a exceção de número vazio.

A migração 0028 não modifica linhas. A restrição transitória de vendas à empresa 1 permanece. A reversão para o índice global exigirá conferência de colisões se, no futuro, forem habilitadas vendas de outros emitentes.
