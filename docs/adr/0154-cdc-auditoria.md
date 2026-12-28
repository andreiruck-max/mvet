# 0154 — Histórico de auditoria e identificação da origem

O laboratório importa os eventos do AuditLog por inclusão. Conserva horário, entidade, identificador da entidade, operação e imagens antes e depois. As imagens históricas são opacas. O importador não executa a ação descrita no registro nem tenta recriar entidades já excluídas.

O 3.0 já registra ações próprias, inclusive a autorização dos vínculos de identidade. Cada evento do 2.0 recebe uma referência única por banco e ID original em lab_audit_origin, com autor original, posição do WAL e chave de destino. Uma colisão mantém o registro local e atribui ao evento importado uma chave livre acima do lote. A regra é exclusiva da linha de auditoria. Não altera as chaves dos documentos comerciais. A sequência pode ter lacunas após falhas.

A cópia exige mapeamento administrativo do autor e não concede acesso. A conferência identifica os eventos pela chave de origem, compara as imagens e verifica o vínculo com o autor de destino. Escritas locais sobre eventos importados e alterações ou exclusões do histórico na origem interrompem a aplicação. A política de preservação exige investigar toda tentativa de apagar a trilha.

AuditStream simula colisão com registro da Agro, reentrega, gravação local posterior, autor desconhecido e retomada após aprovação. A alteração de produto e o respectivo evento são aplicados juntos. A exclusão de um evento histórico é recusada sem avanço do checkpoint. O cenário é sintético. A conferência de todas as identidades e da volumetria da cópia completa permanece pendente.
