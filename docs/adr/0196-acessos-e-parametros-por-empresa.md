# 0196 — Entrada, autorizações e parâmetros por empresa

Decisão de 31/12/2026. Primeira entrega da etapa 11, PR #292, após o #291.
Referência 1f5bdaacc3941f3f66323458bb2a3999cedca4dd na main. Complementa
as ADRs 0063 e 0195. Não requer migration.

## Entrada e identificação

Ao abrir a página inicial sem autorização para o contexto gravado ou para
o contexto inicial, o funcionário volta ao seletor. A aplicação não troca
automaticamente de CNPJ nem cadastra vínculos. Uma URL de módulo continua
sujeita à autorização da empresa da sessão. O seletor reconstrói o menu
conforme as permissões vigentes e não oferece um acesso revogado.

A identidade e a senha são pessoais. A troca de senha mantém a sessão
corrente e o contexto, respeita o fluxo de auditoria existente e não
concede novos vínculos. A administração de funcionários continua reservada
ao administrador. No Grupo, inclusive o administrador precisa escolher uma
empresa para efetuar alterações de acesso.

## Autorização e integridade

Os 48 itens de CAPABILITIES do 2.0 foram preservados com as mesmas
dependências. O 3.0 acrescenta allocate_sale_origin. Cada vínculo explícito
autoriza apenas as permissões marcadas no CNPJ. A Mercadovet pode herdar
o perfil geral. A restrição de banco company_access_legacy_primary_only
impede que a Agro o herde. O par funcionário e empresa é único.

O formulário do vínculo assina administrador, funcionário e empresa. A
assinatura evita reutilizar a tela em outra URL. A verificação de acesso
administrativo, o bloqueio do cadastro e a revisão no servidor continuam
obrigatórios. A consulta de permissão recusa uma empresa fora do escopo.

## Parâmetros e conflitos

A central usa a empresa ativa para nome, margem mínima e depósito padrão.
O corte e o CNPJ não integram esse formulário. Os atalhos de canais,
tributos, comissões, alertas, despesas e Bling usam as rotas de cada empresa.
A configuração fiscal mantém a autorização própria para vigências e
recálculo retroativo. As permissões de consulta de custos e margens são
independentes da operação comercial.

O POST exige um identificador e uma revisão compatíveis com a sessão.
O serviço determina o titular pelo contexto do usuário, bloqueia os registros
e revalida empresa, usuário, vínculo, permissão e revisão antes da escrita.
Duas gravações da mesma revisão têm um único vencedor. O registro de
auditoria identifica qual empresa mudou. Nenhuma venda, obrigação financeira
ou posição de estoque é recriada.

## Verificação

CompanySettingsTests cobre seleção, senha, permissões, parâmetros, troca de
URL e revogação. ConcurrentSettings usa duas conexões PostgreSQL independentes.
ContextMatrixTests verifica o acesso esperado por rota e contexto. A revisão
dos serviços e das rotas de comissões continua separada. Esta entrega não
autoriza acesso a dados reais, alterações de infraestrutura nem implantação.

## Fornecedor comum aos dois CNPJs

A verificação de escopo da sessão impediu a edição por um comprador da Agro
autorizado nos dois CNPJs. A edição estrutural consulta o segundo vínculo
com uma instância independente da identidade, como no cadastro compartilhado
de produtos. O usuário da requisição permanece na Agro. Exigir operação de
compras e gestão de fornecedores em ambos os CNPJs, revalidar os vínculos
sob bloqueio e rejeitar marcador de empresa repetido. As anotações privadas
da Mercadovet continuam fora do formulário e da atualização.
