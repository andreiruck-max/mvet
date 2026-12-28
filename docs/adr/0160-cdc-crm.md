# 0160 — Histórico do CRM no laboratório

A publicação sintética inclui contatos, interações, eventos, pedidos de inativação, liberações iniciais, lotes de importação, regras de recorrência e configuração de entrada. A fazenda ou empresa do contato é texto comercial. A titularidade é gravada em owning_company_id com a Mercadovet. O responsável, o autor, o aprovador e quem liberou o contato usam o mapeamento administrativo existente. A cópia não concede acesso.

Eventos, liberações e interações não podem ser reescritos. A situação de aprovação deve corresponder ao pedido pendente ao fim da transação. O contato que já teve primeira liberação não pode aguardar a primeira liberação novamente. Lotes com chave UUID, regras e limites ficam em tabelas de laboratório separadas para não disparar novas importações nem substituir as configurações operacionais.

CRMStream confere as oito relações, a decisão de inativação, o bloqueio de contato, a reentrega e a rejeição de exclusão de histórico. IntegratedStream inclui o bloqueio e seu evento na transação interrompida do Financeiro e do estoque. O cenário verifica que a mudança desaparece no rollback e chega uma única vez após a retomada.

Faltam a validação das carteiras com usuários reais autorizados e a homologação do CRM operacional da Agro. As restrições atuais de titularidade do CRM permanecem em vigor.
