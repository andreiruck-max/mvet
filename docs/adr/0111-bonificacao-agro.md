# 0111 — Bonificação de fornecedor externo da Agro

Estender a ADR 0025 à compradora Agro com os mesmos controles de origem, revisão, produto e autorização das compras externas. Exigir escolha explícita no rascunho e conferir o CFOP de cada linha. Desconsiderar as parcelas externas apenas na geração do financeiro. Preservar a evidência fiscal aprovada. Frete pago, desconto, conta e parcelas são incompatíveis com esse fluxo.

No recebimento, a quantidade pertence à Agro e a entrada tem custo zero. O valor fiscal não aumenta o estoque valorizado. O cancelamento da ADR 0110 permite ausência de parcelas exclusivamente na bonificação, mantendo as validações do movimento inverso.

A migração 0024 valida a origem e os itens da bonificação e impede a inclusão de parcelas. Ensaiar bloqueios em cópia representativa. A reversão para 0023 é incompatível com bonificações confirmadas da Agro. Após uso, preservar os registros e avaliar restauração separada do backup anterior.
