# 0121 — Venda da Agro vinculada à saída do Bling

Liberar a venda somente pelo documento conferido no contexto individual da Agro. Conferir versão, origem, produtos, unidades, cadastro ativo, valores e termos tributários dentro da transação. Uma divergência comercial exige nova preparação. Preservar o documento aprovado mesmo após mudança externa ou cancelamento local.

O estoque físico permanece compartilhado. Quantidade, referência de custo, movimentos e CMV usam o proprietário e o depósito da venda. O lançamento e a devolução reutilizam os serviços transacionais de vendas. A preparação não cria rascunho persistente em vendas. Uma falha na confirmação desfaz a operação inteira.

O PostgreSQL impede trocar o proprietário de uma venda e cruza empresa em nota, itens, custos e revisões tributárias. A conexão já tem identificador igual ao da empresa por integrations 0016. Não reverter a restrição antiga de empresa única após registrar vendas da Agro. Consultas legadas, alertas e seleção de comissões permanecem na empresa 1. A Agro não admite comissão nesta etapa.
