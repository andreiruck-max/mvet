# 0163 — Operação do CRM por empresa

A migração 0008 conserva os registros e identificadores históricos. Telefone e e-mail não vazios são únicos dentro da empresa. O PostgreSQL valida o par contato e empresa nas interações, eventos, liberações e solicitações. Gatilhos impedem mudar o titular dos registros e lotes. A proteção de histórico existente permanece.

O middleware valida o vínculo na empresa ativa e rejeita o Grupo. Cada formulário confirma o CNPJ selecionado por seu identificador de empresa. Em caso de troca de contexto, a resposta 409 exige reabrir a página. O escopo das views síncronas é restaurado ao fim de cada requisição. Chamadas legadas fora das views continuam no contexto da Mercadovet.

Em MVet Agro, abrir CRM · Pendências ou Carteira de contatos. A distribuição inicial permanece pausada até configuração do administrador. Cada vendedor opera a própria carteira. O administrador consulta o relatório, confirma importações e decide pedidos da empresa selecionada. Não há cópia automática de contatos. A marcação de não contato bloqueia a rotina da ficha correspondente. Uma ficha independente em outro CNPJ não recebe atualização automática.

Os testes em apps.crm.test_company_operations usam dois CNPJs sintéticos. Incluem telefone e e-mail repetidos, filtros por usuário, fila, bloqueio de contato, histórico cruzado, troca de aba, importação repetida, aprovação e relatório. A homologação operacional com usuários reais permanece pendente. Para voltar ao esquema anterior após gravar dados da Agro, restaurar cópia verificada em ambiente independente. As restrições antigas rejeitam dados da segunda empresa.
