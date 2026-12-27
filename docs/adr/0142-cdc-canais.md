# 0142 — Canais de venda e comissionados no laboratório de transição

O consumidor opcional inclui commissions_payee e sales_saleschannel na mesma publicação e no mesmo checkpoint de sales_taxrule. O ensaio exporta um snapshot, importa comissionados antes dos canais e captura uma mudança de percentual durante a cópia. Preserva as chaves da origem e exige um comissionado previamente importado para a Mercadovet. Nomes iguais não vinculam empresas.

Registros com user_id preenchido são recusados até existir correspondência de identidades homologada. Nenhuma permissão é atribuída por coincidência numérica. Colisão com dado local interrompe a transação inteira. A proteção contra alteração direta é restrita ao laboratório. A comparação considera somente os identificadores importados.

O teste usa PostgreSQL descartável, com tabelas sintéticas na origem e migrations do 3.0 no destino. Não representa sincronização de vendas, planos, parcelas ou pagamentos de comissão. Ainda é necessário validar o cadastro de usuários, o restante das relações e a operação contínua.
