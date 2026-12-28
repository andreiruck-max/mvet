# 0150 — Compras de estoque e títulos a pagar no laboratório

O ensaio sintético do PostgreSQL lê o cadastro compartilhado de fornecedores, compras da Mercadovet, itens de estoque, parcelas e revisões financeiras. Aceita apenas vínculos já importados e responsáveis mapeados. Colisões interrompem o lote. A proteção de registros sincronizados também abrange o fornecedor. A captura usa operações diretas na transação de destino, sem chamar os serviços de compra, baixa ou estorno.

Na cópia inicial, o cabeçalho passa pelo estado de rascunho dentro da transação para receber itens e parcelas sob os gatilhos existentes. O documento do fornecedor é fixado pelo gatilho do 3.0 com o dado disponível na cópia. O 2.0 não traz esse campo histórico. Mudanças posteriores no fornecedor preservam a identificação da compra confirmada. A evidência de crédito exclusiva do 3.0 inicia vazia.

O recebimento deve apontar para a operação e os movimentos corretos, incluindo a diferença de custo. O cancelamento de entrada exige contrapartida vinculada. A soma das parcelas contratuais de uma compra normal confirmada deve fechar com o documento. O título pode divergir da parcela em valor e vencimento mediante revisão importada conforme ADR 0050. Na captura incremental o gatilho verifica as imagens anterior e posterior da edição na mesma transação. Uma revisão sem a alteração correspondente impede o avanço.

O cenário PurchaseStream importa R$ 10 em produtos e R$ 2 de frete, recebe duas unidades, revisa a obrigação para R$ 11,50 e muda seu vencimento. Confere pagamento parcial de R$ 5, estorno, cancelamento e reentrega. Uma segunda compra com título de R$ 13 para parcela de R$ 12 sem revisão rejeita o lote inteiro, inclusive a mudança cadastral anterior, mantendo o checkpoint.

Itens sem estoque ficam bloqueados até a importação das categorias e competências. Faltam obrigações fiscais externas, agendamentos, conferência de toda a base e validação da DRE. O ensaio não habilita a sincronização operacional.
