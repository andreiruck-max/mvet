# 0109 — Vínculo manual de itens da Agro

Na criação do rascunho da ADR 0106, o operador pode escolher um produto quando o código fiscal estiver vazio ou faltar correspondência ativa de SKU e unidade. Preservar correspondências automáticas válidas. Aceitar apenas produtos simples ativos e unidades compatíveis, sem conversão.

Registrar o índice da linha, o código original, o ID e o SKU local nas escolhas da própria nota e na auditoria da transação. Preservar o conteúdo fiscal aprovado e os vínculos das outras notas. Edição, confirmação e recebimento validam a escolha novamente. Notas anteriores sem escolha explícita continuam exigindo correspondência direta.
