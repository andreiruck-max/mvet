# 0159 — Interrupção abrupta do leitor e fila sob carga

O laboratório inicia o leitor em processo Python descartável. A primeira interrupção termina o processo antes do commit do destino, depois da aplicação dos eventos. O teste exige rollback do lote, inclusive de estoque, comissões, financeiro e auditoria. A segunda termina o processo no callback posterior ao commit, antes do avanço do slot. A posição persistida deve estar à frente da confirmação. Na reentrega, os contadores não podem aumentar novamente.

A segunda fase intercala 21 transações de 250 eventos com ciclos do leitor. O limite indicativo de 100 mensagens não pode dividir uma transação. Durante 20 ciclos há sempre uma transação pendente. Ao fim, são verificados os 5.250 números de sequência, a fila vazia, o estoque, o pagamento único e o débito do parceiro.

No ensaio local a segunda fase durou 10,47 segundos e a maior distância de WAL amostrada foi 6.244.192 bytes. O tempo inclui a geração e as verificações. O resultado não estima capacidade de produção. O produtor e o leitor se alternam. Restam concorrência prolongada, queda abrupta do servidor e testes em infraestrutura independente. O reinício controlado do PostgreSQL do ADR 0158 permanece separado das interrupções do leitor.
