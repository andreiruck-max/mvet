# 0153 — Livro de comissões no laboratório de transição

A cópia inicial e o fluxo incremental preservam os planos, as parcelas, as condições históricas de cada lançamento, os comandos, os pagamentos, as alocações e os vínculos com títulos da Mercadovet. Os estornos apontam para a tabela de origem de cada evento. As referências precisam pertencer à importação e o autor precisa estar mapeado. O vínculo de título não possui coluna de empresa no esquema de destino. Ele exige o parceiro e o título importados e permanece sujeito ao gatilho de titularidade.

A conferência ocorre ao fim da transação. Ela compara previsão e comissão da venda, recebimentos, liberações proporcionais e alocações por parceiro. Aceita saldo negativo após estorno de recebimento já pago. A compensação continua sendo calculada pelo livro existente. Nenhum serviço financeiro é chamado. Quando o comando traz a operação de baixa, a conferência exige o mesmo título vinculado, parceiro, valor e data e rejeita uma segunda utilização da operação.

O cenário CommissionStream usa venda sintética de R$ 21, lucro antes da comissão de R$ 8 e comissão de R$ 2. A primeira parcela paga e estornada deixa débito de R$ 1. A segunda absorve o débito. Depois do estorno do pagamento e da baixa vinculada, a reentrega conserva uma única saída bancária. O teste verifica o fechamento mensal, gera as três modalidades em PDF e Excel e rejeita a diferença de um centavo sem avançar a posição de leitura.

O teste não representa homologação de uma base real nem validação visual dos arquivos. Permanecem pendentes os demais domínios históricos e o confronto integral com os relatórios do 2.0.
