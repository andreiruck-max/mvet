"""Financial classifications. Only FINANCIAL accrues manual principal in the DRE."""
GROUPS = (
    ('RESULTADO FINANCEIRO', (
        ('FINANCIAL', 'Financeiro / juros', 'Reconhece juros ou rendimentos no resultado financeiro da DRE pela data de origem.'),
    )),
    ('CUSTOS E IMPOSTOS JÁ APROPRIADOS', (
        ('SALES_FREIGHT', 'Frete sobre vendas já apropriado', 'Use para frete já informado na venda. O pagamento não gera nova despesa na DRE.'),
        ('PURCHASE_FREIGHT', 'Frete sobre compras já apropriado', 'Use para frete já incorporado ao custo de aquisição. O pagamento não gera nova despesa na DRE.'),
        ('ACCRUED_TAX', 'Impostos já apropriados', 'Liquida tributos já reconhecidos na operação, sem novo imposto na DRE.'),
        ('ACCRUED_COMMISSION', 'Comissões já apropriadas', 'Liquida comissões já reconhecidas na venda, sem nova despesa na DRE.'),
        ('SALES_RETURN', 'Devolução já apropriada', 'Liquida a devolução registrada na origem, sem repetir receita ou custo.'),
        ('REIMBURSEMENT', 'Reembolso Full já apropriado', 'Liquida o reembolso reconhecido na origem, sem nova receita.'),
        ('DIFAL_ADJUSTMENT', 'Ajuste de DIFAL já apropriado', 'Liquida a diferença fiscal apurada na origem, sem duplicar imposto.'),
        ('MARKETPLACE_FEE', 'Tarifa de marketplace já apropriada', 'Liquida a tarifa já deduzida na venda, sem novo custo.'),
        ('COMMERCIAL_FEES', 'Taxas comerciais já apropriadas', 'Liquida taxas de marketplace, cartão ou outras taxas já reconhecidas, sem nova dedução na DRE.'),
    )),
    ('MOVIMENTAÇÕES PATRIMONIAIS', (
        ('PRINCIPAL', 'Patrimonial / principal', 'Movimentação de ativo ou passivo. O principal fica fora da DRE.'),
        ('LOAN_PRINCIPAL', 'Principal de empréstimos e financiamentos', 'Registra o crédito ou a amortização do principal fora da DRE. Separe os juros.'),
        ('FIXED_ASSET', 'Aquisição de bens e imobilizado', 'Registra a obrigação pela compra de um bem. O principal não é despesa na DRE.'),
        ('CAPITAL_INJECTION', 'Aporte de capital dos sócios', 'Registra capital aportado pelos sócios. A entrada não é receita na DRE.'),
        ('WITHDRAWAL', 'Retirada / distribuição de sócio', 'Registra retiradas e distribuições aos sócios, fora da DRE.'),
    )),
    ('OUTROS LANÇAMENTOS', (
        ('ACCOUNTING_ADJUST', 'Ajuste contábil patrimonial', 'Ajuste identificado de saldos patrimoniais, sem nova receita ou despesa.'),
        ('OPENING', 'Pendência de abertura', 'Obrigação anterior ao corte. Marque a pendência anterior ao corte no título e liquide pelo financeiro. O principal fica fora da DRE.'),
        ('OTHER', 'A classificar', 'Classificação provisória. Um título manual nessa condição gera pendência na DRE.'),
    )),
)
OPERATING = ('OPERATING', 'Operacional')
CHOICES = [OPERATING] + [(code, label) for _, items in GROUPS for code, label, _ in items]
HELP = {code: hint for _, items in GROUPS for code, _, hint in items}
HELP['OPERATING'] = 'Despesa operacional apropriada pelo módulo de origem. Preserve o histórico da obrigação.'


def grouped_choices(*, include_operating=False, direct=False):
    groups = [(group, [(code, label) for code, label, _ in items if not (direct and code == 'OPENING')])
              for group, items in GROUPS]
    if include_operating:
        groups.append(('ORIGEM OPERACIONAL', [OPERATING]))
    return groups
