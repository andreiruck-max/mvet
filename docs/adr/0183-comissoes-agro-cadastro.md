# 0183 — Cadastro e condições de comissão da Agro

O registro AgroPartner mantém o titular dos planos e pagamentos já publicados.
AgroProfile acrescenta tipo, vínculo de funcionário, percentual e situação.
O responsável precisa de acesso ativo à Agro para ser escolhido. Após gerar
histórico, um login já associado ao parceiro não pode ser trocado. O usuário
também precisa da permissão de consulta própria. A tela individual recebe o
titular do login e não aceita identificador de parceiro como filtro de acesso.

Os canais configurados antes da migração commissions 0012 conservam a regra
vigente. É possível optar por acompanhar o cadastro nas próximas confirmações.
O percentual individual tem prioridade sobre o geral da Agro, inclusive zero.
A alteração de um cadastro não converte contratos antigos nem altera taxas
já utilizadas. Para utilizar um parceiro criado pelo canal como escolha
direta, completar seu cadastro. Canal sem regra e sem escolha não gera plano.

Para uma venda manual ou Bling, considerar primeiro a escolha explícita e depois
o canal. Uma comissão fixa marcada e preenchida, inclusive com zero, prevalece
sobre o percentual. Sem responsável, o valor fixo registra apenas custo auditado
pela exceção da ADR 0182. Não cria obrigação de pagamento. As instruções de
rascunho são imutáveis por revisão e só podem apontar para rascunhos da Agro.
As regras congeladas por venda não participam da seleção do padrão de canal.

Planos percentuais preservam a base original sobre produtos ou lucro antes
da própria comissão. Usar o cálculo compartilhado e as revisões de custo e
imposto existentes. A liberação considera principal recebido, incluindo
recebimento parcial, e ignora baixas futuras até sua data. Parcelas previstas
não criam títulos. A memória de auditoria mostra a origem da condição sem
acrescentar a tabela aos relatórios de pagamento e completo.

Antes de reverter a migração, preservar a base e testar a restauração em
ambiente isolado. Remover o cadastro ou as condições de um plano já utilizado
pode perder rastreabilidade e impedir a leitura dos valores fixos.
