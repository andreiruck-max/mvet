# 0168 — Notificações no contexto da Agro

A migração notifications.0003 mantém as linhas históricas da Mercadovet e inclui a empresa na unicidade das condições e das preferências. No PostgreSQL, um gatilho impede a troca de titular e uma chave estrangeira composta impede leituras vinculadas a alertas de outra empresa. O retorno ao esquema anterior exige tratar primeiro as linhas da Agro, sem apagá-las automaticamente.

Com o modo multiempresa habilitado e a Agro ativa, o processamento interno verifica as duas empresas. O saldo e o mínimo da Agro vêm exclusivamente dos saldos e da política comercial desse CNPJ. A falta de política não herda o mínimo da Mercadovet. Margens usam a venda confirmada e vencimentos usam o saldo aberto do título. A configuração geral é compartilhada. O monitoramento de backup permanece único, na administração da Mercadovet.

A API, a central e as preferências usam o contexto individual e as permissões da empresa. Na Agro, a margem exige acesso ao relatório de vendas e às margens. Os atalhos de estoque e margem abrem as respectivas consultas da Agro. Leituras e preferências enviadas de uma aba desatualizada são recusadas. O Grupo não altera alertas.

A criação de alertas locais é independente da captura histórica. As cinco tabelas de notificações continuam pendentes de classificação para a transição. Não foi ativado agendador.
