# 0169 — Títulos manuais da Agro

Em contexto individual da Agro, a tela de títulos manuais permite criar obrigações e direitos sem movimentar o banco. Usa os serviços de liquidação, estorno, cancelamento e edição do Financeiro. A edição com reclassificação exige administrador, versão vigente e motivo. Despesas operacionais continuam no módulo de origem.

A migração finance.0022 autoriza títulos manuais da Agro sem vínculo com parcela de compra, venda ou transferência interempresa. Exige identificação do envio e conta do mesmo titular. A restrição composta de titularidade da conta prevista também verifica o histórico na migração. Uma inconsistência deve interromper o ensaio para análise, sem corrigir ou excluir dados automaticamente. O retorno ao esquema anterior exige tratar previamente os títulos criados na Agro.

A DRE existente reconhece o resultado financeiro na origem e os juros adicionais na baixa, com sinal inverso no estorno. Não apropria novamente fretes, impostos ou comissões classificados como já reconhecidos. Aportes, retiradas e principal dos empréstimos não integram o resultado. Datas de corte e contas são as do CNPJ selecionado. A abertura usa data de origem anterior ao corte.

O PR depende da central de notificações do #264 para encaminhar alertas de recebíveis avulsos à tela do título. Não cria agendamento, chamada bancária, transferência entre contas ou sincronização com a base operacional.
