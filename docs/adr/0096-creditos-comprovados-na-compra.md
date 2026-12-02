# ADR 0096 — Créditos recuperáveis de compras por CNPJ

O master registra no cadastro da empresa a referência da orientação contábil que permite apropriar créditos de compra. O padrão é vazio. Para reduzir o custo de uma linha, o operador informa o valor do crédito e a referência do documento ou apuração que o comprova. A elegibilidade e o valor são definidos pela contabilidade. O destaque de um tributo no XML, por si só, não gera crédito.

A gravação do rascunho e sua confirmação validam a empresa e as referências dos itens. Na confirmação, a regra vigente fica registrada na auditoria e os itens são congelados. O bloqueio na transição do rascunho também se aplica no PostgreSQL. A alteração posterior da regra vale para as próximas confirmações. A migração acrescenta campos vazios e conserva os documentos já confirmados, as parcelas, o livro e os snapshots históricos.
