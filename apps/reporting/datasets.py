"""Authorized report projections shared by HTML and file exports."""
from dataclasses import dataclass, field
from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from apps.core.services import require
from . import forms, selectors


@dataclass
class Dataset:
    title: str
    headers: list
    rows: list
    notes: str = ''
    totals: dict = field(default_factory=dict)
    cash: list = field(default_factory=list)
    cash_mode: str = 'actual'


def classified_dataset(flow, d):
    columns = [('Pago','paid'), ('Recebido','received'), ('A pagar','payable'), ('A receber','receivable')]
    result = Dataset('Fluxo por classificação', ['Data','Classificação',*[label for label,_ in columns]],
        [[r['date'],r['label'],*[r[key] for _,key in columns]] for r in flow['rows']],
        'Baixas pela data efetiva, líquidas de estornos. Pendentes pelo principal em aberto. '
        + ('Vencidos projetados para hoje.' if d['mode']=='projected' else 'Pendentes por vencimento.'),
        totals={label:flow['totals'][key] for label,key in columns})
    if d['category']=='all_classified':
        result.sections = [Dataset('Resumo por classificação', ['Classificação',*[label for label,_ in columns]],
            [[label,*[amounts[key] for _,key in columns]] for label,amounts in flow['by_category']])]
    return result


def metrics_for(user, metrics):
    keys = ['name', 'id', 'count', 'products_amount', 'discount', 'shipping_received', 'revenue_adjustment', 'revenue', 'ticket']
    if user.has_perm('core.view_costs'): keys += ['cmv']
    if user.has_perm('core.view_margins'): keys += ['before_tax', 'contribution', 'margin', 'shipping_paid', 'fees', 'extra_costs_total', 'tax_amount', 'difal', 'commission', 'other_costs']
    scope = getattr(user, '_mvet_company_scope', None)
    if scope and scope.company_ids == (2,) and 'commission' in keys and 'cmv' not in keys:
        keys.remove('commission')
    return {key: metrics[key] for key in keys if key in metrics}


def bound(rows):
    if rows.count() > 10000:
        raise ValidationError('O relatório ultrapassa 10.000 registros. Reduza o período ou os filtros; nenhum registro foi omitido.')
    return rows


def sales_dataset(user, d, *, page_rows=None):
    require(user, 'core.view_sales_report')
    from .dashboard_scope import dashboard_company
    owner = dashboard_company(user)
    all_rows = selectors.sale_rows(d, company_id=owner)
    rows = (bound(all_rows) if page_rows is None else page_rows.filter(company_id=owner)).prefetch_related('items__product')
    costs, margins = user.has_perm('core.view_costs'), user.has_perm('core.view_margins')
    headers = ['DATA','NF','VALOR','DESCONTO','FRETE RECEBIDO','TOTAL','FRETE PAGO','DIF FRETE']
    if costs: headers += ['CMV histórico']
    if margins: headers += ['Margem antes de tributos e taxas']
    headers += ['SIMPLES','TAXAS']
    if margins: headers += ['Margem de contribuição']
    headers += ['PRODUTOS','SÉRIE','CANAL','ESTOQUE','SITUAÇÃO','EXTRAS / MDR','DIFAL','COMISSÃO','OUTROS CUSTOS','AJUSTE GERENCIAL DA RECEITA']
    if margins: headers += ['Margem %','Alerta']
    values = []
    for sale in rows:
        confirmed = sale.status == 'CONFIRMED'
        row = [sale.date,sale.invoice_number or sale.reference,sale.products_amount,sale.discount,sale.shipping_received,sale.revenue,sale.shipping_paid,sale.shipping_received-sale.shipping_paid]
        if costs: row += [sale.effective_cmv if sale.status != 'DRAFT' else None]
        if margins: row += [sale.revenue-sale.effective_cmv-sale.shipping_paid if confirmed else None]
        row += [sale.tax_amount if sale.status != 'DRAFT' else None,sale.fees]
        if margins: row += [sale.contribution if confirmed else None]
        row += ['\n'.join(f'{i.quantity:,.4f}'.replace(',', 'X').replace('.', ',').replace('X', '.') + f' × {i.name_snapshot or i.product.name}' for i in sale.items.all()),sale.invoice_series,str(sale.channel),str(sale.location),sale.get_status_display(),sale.extra_costs_total,sale.difal,sale.commission,sale.other_costs,sale.revenue_adjustment]
        if margins: row += [sale.margin_percent/100 if confirmed and sale.margin_percent is not None else None,sale.margin_label if confirmed else 'Fora do resultado']
        values.append(row)
    if owner == 2 and not costs:
        position = headers.index('COMISSÃO')
        headers.pop(position)
        for row in values:
            row.pop(position)
    # Complete rows in each channel; pagination and collapsed HTML sections never apply.
    channel_index=headers.index('CANAL')
    values.sort(key=lambda row: (row[channel_index], row[0], len(str(row[1])), str(row[1])))
    note = 'Totais incluem somente confirmadas. Valores em R$.'
    if costs:
        note += ' CMV inclui correções auditadas. Custo original preservado no histórico da venda.'
    result=Dataset('Vendas', headers, values, note, metrics_for(user, selectors.sales_summary(all_rows)))
    result.groups=[]
    for channel_id, name in all_rows.order_by('channel__name').values_list('channel_id','channel__name').distinct():
        name=name or 'None'
        import re
        sheet_name=re.sub(r'[\\/*?:\[\]]',' ',name).strip()[:20]+' · '+str(channel_id or 0)
        group=Dataset(sheet_name[:31], headers, [row for row in values if row[channel_index]==name], name,
                      metrics_for(user, selectors.sales_summary(all_rows.filter(channel_id=channel_id))))
        result.groups.append(group)
    return result


def build(kind, user, query):
    from apps.finance.forms import CashForm, FilterForm as TitlesForm
    from apps.expenses.forms import FilterForm as ExpensesForm
    from apps.purchases.forms import FilterForm as PurchasesForm
    form_class = {'sales':forms.SalesForm,'dashboard':forms.PeriodForm,'dre':forms.PeriodForm,'payables':forms.PayablesForm,'cash':CashForm,'titles':TitlesForm,'expenses':ExpensesForm,'purchases':PurchasesForm}.get(kind)
    permissions = {'sales':'view_sales_report','dashboard':'view_dashboard','dre':'view_dre','payables':'view_finance','cash':'view_finance','titles':'operate_finance','expenses':'view_expense_reports','purchases':'view_purchase_reports','stock':'view_stock'}
    if kind not in permissions: raise PermissionDenied
    if kind == 'titles' and user.has_perm('core.view_finance'): pass
    else: require(user,'core.'+permissions[kind])
    d = {}
    agro_orders = False
    if kind == 'purchases':
        from .dashboard_scope import dashboard_company
        agro_orders = dashboard_company(user) == 2
    if kind == 'expenses':
        from .dashboard_scope import dashboard_company
        from apps.expenses.forms import AgroExpenseFilter
        from apps.expenses.selectors import list_filters
        company_id = dashboard_company(user)
        accrual = query.get('accrual') == '1'
        if company_id == 2:
            form_class = AgroExpenseFilter
        if not accrual:
            query = list_filters(query)
    if form_class:
        if kind in ('dashboard', 'dre'):
            from .dashboard_scope import dashboard_company
            company_id = dashboard_company(user)
            form = forms.DashboardPeriodForm(query or {'period':'month'}, company_id=company_id)
        elif kind == 'sales':
            from .dashboard_scope import dashboard_company
            form = form_class(query or {'period':'month'}, company_id=dashboard_company(user))
        elif agro_orders:
            form = form_class(query)
        else:
            form = form_class(query or {'period':'future' if kind == 'payables' else 'month'})
        if not form.is_valid(): raise ValidationError('; '.join(f'{key}: {", ".join(errors)}' for key,errors in form.errors.items()))
        d = form.cleaned_data
    if kind == 'sales':
        if query.get('scope') != 'channel':
            d['channel'] = None
        result = sales_dataset(user,d)
    elif kind == 'dashboard':
        rows = [metrics_for(user,x) for x in selectors.channel_summary(d, company_id=company_id)]
        keys = ['name','count','products_amount','discount','shipping_received','revenue_adjustment','revenue','ticket']
        headers = ['Canal','Vendas','Produtos','Desconto','Frete recebido','Ajuste gerencial da receita','Receita operacional','Ticket médio']
        if user.has_perm('core.view_costs'): keys += ['cmv']; headers += ['CMV']
        if user.has_perm('core.view_margins'): keys += ['before_tax', 'contribution','margin']; headers += ['Resultado antes do imposto','Contribuição','Margem (pontos percentuais)']
        result = Dataset('Faturamento por canal',headers,[[r.get(k) for k in keys] for r in rows],totals=metrics_for(user,selectors.sales_summary(selectors.sale_rows(d, company_id=company_id))))
    elif kind == 'stock':
        from apps.inventory.selectors import catalog, selected_location
        from apps.products.pricing import sale_price, retail_location
        from apps.core.models import Company
        from .dashboard_scope import dashboard_company
        owner = dashboard_company(user)
        markup = Company.objects.get(pk=owner).default_markup
        result = Dataset('ESTOQUE MVET',['SKU','PRODUTO','QTD','UNIDADE','PREÇO DE VENDA'],[],'Posição atual. Kits virtuais: quantidade disponível pelos componentes, sem estoque próprio.')
        costs = user.has_perm('core.view_costs')
        if costs: result.headers = ['SKU','PRODUTO','QTD','CUSTO','VALOR TOTAL','UNIDADE','PREÇO DE VENDA']
        if owner == 2:
            from apps.inventory.selectors import agro_catalog, price_agro_rows
            rows, location, _, retail, costs = agro_catalog(user, query)
            products = bound(rows)
            price_agro_rows(products, location, retail)
            show_prices = retail is not None
        else:
            location, _ = selected_location(query)
            products = bound(catalog(query, location, include_value=costs))
            show_prices = location is not None and location == retail_location()
        if not show_prices: result.headers.pop()
        result.notes = 'Depósito: ' + (location.name if location else 'Nenhum') + '. Valor pelo custo médio do depósito. Kits sem estoque próprio.'
        result.locations = Dataset('Estoque por local', ['SKU', 'PRODUTO', 'LOCAL', 'QTD'], [])
        if owner == 2:
            result.notes += ' Kits em unidades possíveis, sem somar valor. Preço pelo depósito de referência.'
        for p in products:
            physical = p.kind != 'KIT'
            qty = p.stock_quantity if physical or owner == 2 else None
            row = [p.sku, p.name, qty]
            if costs:
                row += [p.stock_cost if physical or owner == 2 else None, p.stock_value if physical else None]
            row.append(p.unit)
            if show_prices:
                if owner == 2:
                    row.append(p.list_price)
                else:
                    row.append(sale_price(p, p.stock_cost, markup) if physical else None)
            result.rows.append(row)
            if physical and p.stock_position_id is not None:
                result.locations.rows.append([p.sku, p.name, str(location), qty])
    elif kind == 'cash' and d.get('category'):
        from apps.finance.selectors import classified_cash_report
        flow = classified_cash_report(d)
        result = classified_dataset(flow, d)
    elif kind == 'cash':
        from apps.finance.selectors import daily_cash
        rows,_ = daily_cash(d['start'],d['end'],d['account'].pk if d.get('account') else None,active_only=True)
        if d.get('mode') != 'projected':
            rows = [row for row in rows if row['account'] is not None]
        if len(rows)>10000: raise ValidationError('Reduza o período ou selecione uma conta (máximo 10.000 posições).')
        mode=d.get('mode') or 'actual'
        label='Realizado + previsto' if mode=='projected' else 'Somente realizado'
        result = Dataset('Fluxo de Caixa',['Data','Conta','Saldo inicial realizado','Entradas realizadas','Saídas realizadas','Saldo realizado','Saldo projetado'],[[r['date'],str(r['account'] or 'Sem conta definida'),r['initial'],r['credits'],r['debits'],r['final'],r['projected']] for r in rows],f'Quadro por conta: {label}. Os títulos em aberto entram na projeção por vencimento.',cash=rows,cash_mode=mode)
    elif kind == 'titles':
        from apps.finance.selectors import titles
        result = Dataset('Contas a pagar e receber',['Tipo','Descrição','Favorecido','Vencimento','Valor','Baixado','Pendente','Situação','Conta prevista','Classificação'],[[t.get_direction_display(),t.description,t.counterparty,t.due_date,t.amount,t.settled,t.remaining,t.display_status,str(t.account or ''),t.get_category_display()] for t in bound(titles(d))])
    elif kind == 'expenses' and accrual:
        from apps.expenses.selectors import expense_report
        groups, totals = expense_report(d, company_id=company_id)
        labels = {'OPERATING':'Operacional', 'FINANCIAL':'Financeira',
                  'DEPRECIATION':'Depreciação e amortização', 'NONE':'A classificar'}
        result = Dataset('Despesas por competência', ['Categoria histórica', 'Natureza', 'Quantidade', 'Valor'],
            [[g['label'], labels[g['nature']], g['count'], g['amount']] for g in groups],
            'Despesas registradas por competência, sem cancelamentos.',
            totals={label: totals[key] for key, label in labels.items()})
    elif kind == 'expenses':
        from apps.expenses.selectors import ledger
        def historical_category(e):
            path=e.category_snapshot.get('path',[])
            return f"{path[-1]['code']} · {path[-1]['name']}" if path else 'A classificar'
        records = ledger(d, company_id=company_id)
        if len(records) > 10000:
            raise ValidationError('O relatório ultrapassa 10.000 registros. Reduza o período ou os filtros.')
        result = Dataset('Despesas',['Competência','Descrição','Favorecido','Categoria','Valor','Vencimento','Situação','Origem','NF / série','Pago','Pendente','Parcelas (rateio da compra)'],
            [[e.competence,e.description,e.counterparty or str(getattr(e,'supplier','') or ''),historical_category(e),e.amount,
              e.due,e.situation,e.origin, f'{e.purchase.document} / {e.purchase.series}' if e.origin=='Compra' else '',
              e.paid,e.pending,'\n'.join(f'{p.number} · {p.due:%d/%m/%Y} · pago {p.paid:.2f} · saldo {p.remaining:.2f}'
                                       for p in getattr(e,'parts',[]))] for e in records])
    elif kind in ('purchases','payables'):
        from apps.purchases.selectors import purchases, current_installments
        if kind == 'purchases':
            if agro_orders:
                from apps.purchases.selectors import agro_purchases
                orders, terms = agro_purchases(d)
            else:
                orders, terms = purchases(d), current_installments()
            ids = bound(orders).values('pk')
            rows = terms.filter(purchase_id__in=ids).select_related('purchase__supplier','financial_title').prefetch_related('purchase__items__product','purchase__installments')
        else:
            from .dashboard_scope import dashboard_company
            from apps.purchases.selectors import agro_installments
            owner = dashboard_company(user)
            payable_rows = bound(selectors.payables(d, company_id=owner))
            commitments = dict(payable_rows.values_list('purchase_installment_id', 'commitment'))
            terms = agro_installments() if owner == 2 else current_installments()
            rows = terms.filter(pk__in=commitments).select_related(
                'purchase__supplier', 'financial_title').prefetch_related('purchase__items__product','purchase__installments')
        result = Dataset('Compras',['DATA COMPRA','NF','FORNECEDOR','PARCELA','VCTO','VALOR','PRODUTOS','SITUAÇÃO','PENDENTE'],[],'Uma linha por parcela; não somar o valor total da compra repetidamente.')
        if kind == 'purchases':
            commitments = {}
        for i in bound(rows).order_by('current_due_date','pk'):
            p=i.purchase; result.rows.append([p.date,p.document,str(p.supplier),f'{i.number}/{len(p.installments.all())}',i.effective_due_date,i.effective_amount,' + '.join(f'{j.quantity} × {j.name_snapshot or j.product.name}' for j in p.items.all()),i.display_status,0 if agro_orders and i.status=='CANCELLED' else commitments.get(i.pk,i.remaining)])
        if kind=='payables':
            result.headers[-1]='COMPROMISSO'
            totals = selectors.payable_totals(payable_rows)
            result.totals = {'Compromissos': totals['commitment'], 'Principal': totals['amount'],
                             'Baixado': totals['paid'], 'Pendente': totals['pending']}
            result.notes+=' Inclui baixas de hoje e futuras; pagamentos anteriores a hoje são retirados dos compromissos.'
        if kind=='purchases':
            for p in orders.filter(installments__isnull=True).prefetch_related('items__product'):
                result.rows.append([p.date,p.document,str(p.supplier),'Sem parcelas',None,p.total,' + '.join(f'{j.quantity} × {j.name_snapshot or j.product.name}' for j in p.items.all()),p.get_status_display(),None])
            if len(result.rows)>10000: raise ValidationError('Reduza os filtros (máximo 10.000 linhas).')
    else:
        r=selectors.dre(d, company_id=company_id);s=r['sales']
        data=[('Receita bruta',s['products_amount']),('Descontos',-s['discount']),('Frete recebido',s['shipping_received']),('Ajuste gerencial da receita',s['revenue_adjustment']),('Receita operacional',s['revenue']),('CMV',-s['cmv'])]
        for k,label in [('shipping_paid','Frete pago'),('fees','Taxas'),('extra_costs_total','Extras / MDR'),('tax_amount','Imposto'),('difal','DIFAL'),('commission','Comissão'),('other_costs','Outros custos')]:data.append((label,-s[k]))
        data += [('Margem de contribuição',s['contribution'])]
        data += [('Despesa operacional · '+g['label'],-g['amount']) for g in r['groups'] if g['nature']=='OPERATING']
        if not r['channel_only']:data += [('EBITDA gerencial',r['ebitda'])]
        data += [('Depreciação / amortização',-r['expenses']['DEPRECIATION'])]
        data += [('Despesa financeira · '+g['label'],-g['amount']) for g in r['groups'] if g['nature']=='FINANCIAL']
        data += [('Receitas financeiras adicionais',r['financial']['income']),('Despesas financeiras adicionais',-r['financial']['expense'])]
        if not r['channel_only']:data += [('Resultado gerencial',r['result'])]
        pending=f" Resultado PARCIAL: despesas a classificar R$ {r['expenses']['NONE']:.2f}; títulos a conferir R$ {r['financial']['unresolved']:.2f}; abatimentos R$ {r['financial']['discounts']:.2f}. Não incluídos automaticamente no resultado."
        result=Dataset('DRE gerencial',['Descrição','Valor'],data,'Regime de competência. Depreciação/amortização conforme registros manuais, sem caixa.'+(pending if r['provisional'] else '')+(' Canal: despesas corporativas sem rateio; resultado da empresa não calculado.' if r['channel_only'] else ''))
    if form_class:
        labels=[]
        for key,value in d.items():
            if value not in (None,'') and key not in ('period','sort'): labels.append(f'{form.fields[key].label}: {value}')
        result.notes='; '.join(labels)+'. '+result.notes
    return result
