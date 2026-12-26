# 0132 — Conferência bancária por conexão

A conta local define a empresa do vínculo bancário. O catálogo, o extrato e a fila usam a conexão dessa empresa. A mesma identificação externa pode ocorrer em duas conexões. O vínculo entre empresas distintas permanece impedido pelo banco e é rejeitado antes da gravação.

A sessão determina quais contas o usuário pode consultar. Em contexto multiempresa, o envio deve identificar uma única empresa igual à da sessão. O Grupo não acessa o extrato individual. O master configura o vínculo. Consultar o histórico exige acesso financeiro e atualizar exige também acesso de leitura ao Bling.

O worker reconstrói o contexto pelo proprietário da conta e recarrega as permissões do solicitante antes de cada página e da publicação. Em caso de revogação, a coleta é interrompida e o histórico salvo permanece disponível. O espelho é publicado depois das páginas de movimentos e exclusões.

A comparação é diária, com diferença de saldo condicionada à cobertura e ao saldo de abertura. A consulta não altera livros financeiros nem presume correspondência entre movimentos individuais. O esquema atual comporta os dois CNPJs.
