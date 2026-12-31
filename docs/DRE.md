# DRE gerencial — Fase 7
Estado: relatório HTML/API implementado e validado no PR #16. Política de reconhecimento detalhada no ADR 0013.

| Linha | Fonte por competência |
|---|---|
| Receita bruta | Valor dos produtos nas vendas confirmadas |
| Descontos | Redução das vendas |
| Frete recebido | Receita adicional |
| Receita operacional | Produtos − descontos + frete recebido |
| CMV | Snapshots históricos dos itens |
| Custos variáveis | Frete pago, taxas, comissão, imposto, DIFAL e outros |
| Margem de contribuição | Receita operacional − CMV − variáveis |
| Despesas operacionais | Despesas por competência e plano |
| EBITDA gerencial | Margem − despesas operacionais antes de depreciação/amortização |
| Depreciação/amortização | Quando implementadas |
| Resultado financeiro | Juros e receitas financeiras |
| Resultado gerencial | EBITDA − depreciação/amortização + resultado financeiro |

Compra de estoque não é despesa imediata. Transferências, aportes, retiradas patrimoniais, abertura e principal de dívida não são operação da DRE. Venda a prazo é competência hoje e caixa na liquidação.
Filtros por período/canal não devem ratear despesas comuns arbitrariamente: exibir despesas não atribuídas separadas ou adotar rateio documentado.
Não apresentar gráfico/KPI antes de reconciliar fontes com movimentos e snapshots.

Fase 6 entrega Expense ativo por competência e natureza histórica (OPERATING, FINANCIAL ou não classificada). Obrigação e pagamento vinculados não duplicam despesa. Correção auditada de classificação altera o relatório da competência original. Não classificados aparecem explicitamente. Juros de liquidação seguem a política de reconhecimento abaixo. Ver docs/EXPENSES.md.

## Política implementada
- Vendas confirmadas por data comercial; cancelamento integral exclui a venda, sem recalcular CMV. Vigência tributária retroativa autorizada reflete os valores auditados vigentes.
- Expense ativo por competência e natureza histórica; pagamento do título associado não repete despesa. Reclassificações explícitas alteram o histórico gerencial com revisão.
- Título **manual**, financeiro, não legado e sem vínculo de despesa/compra/venda: reconhece integralmente na data de origem, tratada como competência. Pagamento ou parcelamento não altera esse reconhecimento. Para juros ainda não incorridos, informe a data de competência efetiva, não a contratação do empréstimo. Principal patrimonial nunca entra.
- Acréscimo/juros do campo de liquidação representa valor adicional apurado naquela data, fora do principal já reconhecido. Estorno inverte esse adicional na data efetiva do estorno. Não registrar o mesmo valor também como despesa ou outro título financeiro.
- Descontos/abatimentos de liquidação podem ser retenção de taxas já lançadas na venda; não são classificados automaticamente como resultado financeiro. O volume de abatimentos e seus estornos no período aparece como pendência, sem compensação silenciosa. Sem correção/classificação do evento, resultado permanece parcial.
- Títulos manuais operacionais/a classificar não têm competência validada no módulo Expense; aparecem como pendência. Não são somados automaticamente como despesa nem inferidos do débito bancário.
- Não classificados e pendências tornam o resultado **PARCIAL**. Depreciação/amortização ainda não são registradas; último subtotal se chama **Resultado gerencial antes de depreciação/amortização**.
- Filtro por canal calcula apenas sua contribuição; despesas da empresa são mostradas separadas. EBITDA e resultado gerencial por canal não são calculados sem política de rateio.

O relatório consulta a situação atual dos registros, não uma versão congelada no fechamento do mês. Correções/cancelamentos autorizados podem alterar períodos anteriores. Fechamento contábil, razão oficial e ajustes de competência por apropriação diária ainda não fazem parte do ERP gerencial.

A receita inclui ajuste gerencial explícito definido pelo master (ADR 0016): produtos − desconto + frete recebido + ajuste. A DRE e suas exportações mostram o ajuste em linha própria; não é CMV, imposto ou taxa. Rascunhos incompletos e vendas canceladas não integram os totais.

## DRE da Agro e do grupo

Com o contexto multiempresa habilitado, selecionar MVet Agro → DRE da Agro ou Grupo → DRE do grupo. A permissão de DRE inclui custos e margens. A soma requer acesso ao grupo e à DRE nos dois CNPJs. Selecionar o período ou deixar a opção de período em branco e informar as duas datas. O limite é 366 dias.

A leitura por competência segue os critérios acima, inclusive depreciação classificada abaixo do EBITDA. Os itens de uso e consumo entram pela competência corrigida, mesmo com pagamento parcial. A diferença do fornecimento já coberta pelo CMV efetivo pertence à data da venda. A entrada e o estorno correspondentes não geram outra despesa. Diferenças de entradas comuns permanecem no resultado operacional.

A coluna de soma gerencial usa valores sem arredondamento intermediário. Transferir propriedade não cria venda ou receita na DRE. A mesma chave em venda confirmada e documento de fornecimento suspende a soma até conferência. Ver ADR 0124 para os limites da consulta.

## Resultado interempresas · ADR 0125

No contexto individual da emitente, o master abre **Conferência interempresas**, informa o imposto próprio apurado na nota e a evidência. O valor é o total da nota referente ao imposto da fornecedora, sem repetir despesas. Para corrigir, registrar outra versão. Em Vendas manuais sem chave, selecionar o período e justificar a classificação externa ou vincular a duplicidade a um fornecimento ativo. Corrigir duplicidades na origem.

Em **Grupo → DRE do grupo**, comparar as empresas, a soma, as eliminações e o consolidado. Abrir a memória por emitente e verificar as pendências. A consolidação substitui a soma simples da ADR 0124 quando não houver impedimentos. O imposto permanece no resultado e a diferença realizada corrige o custo da venda ao cliente, inclusive em mês anterior.

## DRE individual e consulta das origens no 3.0

Na Mercadovet e na MVet Agro, selecione o período e abra o valor do mês
ou do acumulado com perfil de administrador. A página lista os registros
e a participação de cada um no total. O retorno preserva a consulta.
Se a empresa mudar ou o link for antigo, abra a DRE novamente.

A análise de canal termina na contribuição. Remova o filtro para conferir
despesas, EBITDA e resultado líquido. O PDF e o Excel usam o acumulado
do período. As eliminações da visão Grupo continuam gerenciais. Ver ADR 0194.
