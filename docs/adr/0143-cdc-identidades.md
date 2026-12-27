# 0143 — Associação de usuários no laboratório de comissões

Na base descartável, o superusuário registra a correspondência entre banco, usuário e comissionado de origem e uma conta de destino. A aprovação é auditada e exige usuário ativo, sem superusuário, com acesso à Mercadovet e permissão de consultar as próprias comissões. A autorização não cria logins nem altera credenciais ou concessões. O teste usa aprovação explícita por função interna. Não há tela de aprovação em produção.

A verificação traduz as chaves antes de comparar os registros. Um ID coincidente da Agro é insuficiente. A perda de acesso interrompe a validação de vínculos ativos. Remover o vínculo continua permitido e invalida a associação para impedir reaproveitamento. A troca direta de titular permanece bloqueada. Exige-se desvinculação antes de nova aprovação.

Limites do ensaio: a origem é sintética e a identidade é atestada pelo administrador. Não há sincronização de usuários, concessão automática de acesso ou validação documental de pessoas. Antes da operação real é necessário homologar a correspondência de identidades da cópia histórica e a gestão de conflitos.
