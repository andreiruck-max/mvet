# 0144 — Catálogo compartilhado no laboratório CDC

A origem descartável representa as colunas de marcas, categorias, produtos e composições de kits da versão 2.0. O destino usa as tabelas migradas do Django. O snapshot importa primeiro as referências e depois os produtos e as composições. A captura preserva IDs e SKUs textuais e exige que as referências pertençam à importação. A colisão com um SKU local interrompe o lote, sem fusão por nome ou código.

A política de preço fixo, markup e mínimo segue a migration products 0006 para a Mercadovet. A conferência compara também os campos derivados. A política da Agro permanece independente. A exclusão de um produto com política de outra empresa bloqueia o lote. Os vínculos protegidos do banco continuam vigentes. Os dados compartilhados do cadastro, como a descrição do produto, são visíveis nos dois contextos.

O ensaio não recria movimentos nem recalcula custos. Preserva os campos históricos do produto. Não comprova a migração dos saldos por local e CNPJ, das movimentações ou do CMV. A leitura integral de verificação, as travas e os ajustes de sequência devem ser avaliados em escala antes de uso operacional. Nenhuma configuração real é habilitada.
