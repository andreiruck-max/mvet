"""Master-only DRE source navigation; never mutates accounting records."""
from decimal import Decimal
from urllib.parse import urlencode
from django.core import signing
from django.http import Http404
from django.urls import reverse
from apps.expenses.models import Expense
from apps.expenses.purchase_rows import items as purchase_items
from . import selectors

SALES=[('products_amount','Receita bruta · produtos'),('discount','(−) Descontos'),
 ('shipping_received','(+) Frete recebido'),('revenue_adjustment','(+/−) Ajuste gerencial da receita'),
 ('revenue','Receita operacional'),('cmv','(−) CMV histórico'),('shipping_paid','(−) Frete das vendas'),
 ('fees','(−) Taxas de canal'),('extra_costs_total','(−) Taxas extras / MDR'),('commission','(−) Comissão'),
 ('tax_amount','(−) Impostos sobre vendas'),('difal','(−) DIFAL'),('other_costs','(−) Outros custos variáveis'),
 ('contribution','Margem de contribuição')]
SALT='dre-source-v2'

def source_scope(data, company_id):
    return dict(company=company_id, start=data['start'].isoformat(), end=data['end'].isoformat(),
                channel=data['channel'].pk if data.get('channel') else None)


def signed_source(spec, data, *, company_id=1):
    scope = source_scope(data, company_id)
    return signing.dumps({'scope': scope, 'spec': spec}, salt=SALT, compress=True)


def url(spec, data, *, company_id=1):
    scope = source_scope(data, company_id)
    params = dict(start=scope['start'], end=scope['end'], source=signed_source(spec, data, company_id=company_id))
    if scope['channel'] is not None:
        params['channel'] = scope['channel']
    return reverse('dre_sources') + '?' + urlencode(params)


def lines(report, data, master, *, company_id=1):
    result = []
    def add(label, value, spec=None, total=False):
        link = url(dict(spec, label=label), data, company_id=company_id) if master and spec else None
        result.append(dict(label=label, value=value, total=total, url=link))
    for key,label in SALES:add(label,report['sales'][key],{'kind':'sale','field':key},key in ('revenue','contribution'))
    add('(−) Despesas operacionais da empresa',report['expenses']['OPERATING'],{'kind':'nature','nature':'OPERATING'})
    if not report['channel_only']:add('EBITDA gerencial',report['ebitda'],{'kind':'aggregate','field':'ebitda'},total=True)
    add('(−) Depreciação / amortização',report['expenses']['DEPRECIATION'],{'kind':'nature','nature':'DEPRECIATION'})
    add('(−) Despesas financeiras por competência',report['expenses']['FINANCIAL'],{'kind':'nature','nature':'FINANCIAL'})
    add('(+) Receitas financeiras e juros adicionais',report['financial']['income'],{'kind':'financial','direction':'RECEIVE'})
    add('(−) Títulos financeiros e juros adicionais',report['financial']['expense'],{'kind':'financial','direction':'PAY'})
    if not report['channel_only']:add('Resultado gerencial',report['result'],{'kind':'aggregate','field':'result'},total=True)
    if master:
        for group in report['groups']:
            group['url']=url({'kind':group['source_kind'],'snapshot':group.get('snapshot'),'label':group['label']},data,company_id=company_id)
    return result

def filter_group(rows, field, spec):
    from django.db.models import Q
    snapshot = spec.get('snapshot') or {}
    nature = spec.get('nature') or snapshot.get('nature','NONE')
    match = Q(**{field+'__nature':nature})
    if nature == 'NONE':
        match |= Q(**{field:{}}) | Q(**{field+'__nature':'UNCLASSIFIED'})
    if spec['kind'] != 'nature':
        return rows.filter(**{field:snapshot})
    return rows.filter(match)


def sources(token, data, *, company_id=1):
    try:
        signed = signing.loads(token, salt=SALT)
    except signing.BadSignature:
        raise Http404('Origem inválida.') from None
    if signed.get('scope') != source_scope(data, company_id):
        raise Http404('Confira a empresa e os filtros da DRE.')
    spec = signed['spec']
    rows = source_rows(spec, data, company_id)
    rows.sort(key=lambda row: (row['date'], row['origin']))
    return spec, rows, sum((row['amount'] for row in rows), Decimal(0))


def source_rows(spec, data, company_id):
    agro = company_id == 2
    kind=spec.get('kind');rows=[]
    def add(date,origin,description,amount,route,pk):
        if amount:rows.append(dict(date=date,origin=origin,description=description,amount=amount,url=reverse(route,args=[pk])))
    dates=(data['start'],data['end'])
    if kind == 'aggregate' and spec.get('field') in ('ebitda', 'result') and not data.get('channel'):
        parts = [
            ('Margem de contribuição', 1, dict(kind='sale', field='contribution')),
            ('Despesa operacional', -1, dict(kind='nature', nature='OPERATING')),
        ]
        if spec['field'] == 'result':
            parts += [
                ('Depreciação', -1, dict(kind='nature', nature='DEPRECIATION')),
                ('Despesa financeira', -1, dict(kind='nature', nature='FINANCIAL')),
                ('Receita financeira', 1, dict(kind='financial', direction='RECEIVE')),
                ('Título financeiro e juros', -1, dict(kind='financial', direction='PAY')),
            ]
        for label, sign, component in parts:
            for row in source_rows(dict(component, label=label), data, company_id):
                row['amount'] *= sign
                if component['kind'] != 'sale':
                    row['description'] = label + ' · ' + row['description']
                rows.append(row)
    elif kind=='sale' and spec.get('field') in dict(SALES):
        for sale in selectors.sale_rows({**data,'status':'CONFIRMED'}, company_id=company_id):
            add(sale.date,'Venda '+sale.reference,spec['label'],getattr(sale,'effective_cmv' if spec['field']=='cmv' else spec['field']),'sale_detail',sale.pk)
        if not data.get('channel'):
            from .intercompany import supplier_rows
            for internal in supplier_rows(company_id, *dates):
                field = 'revenue' if spec['field'] == 'products_amount' else spec['field']
                if not internal['problem'] and internal.get(field):
                    params = urlencode({'start':dates[0], 'end':dates[1]})
                    ref = f"Fornecimento NF {internal['number']}/{internal['series']}"
                    rows.append(dict(date=internal['day'], origin=ref, description=spec['label'],
                        amount=internal[field], url=reverse('group_review')+'?'+params+'#nf-'+internal['key']))
    elif kind in ('nature','expense','purchase','inventory'):
        nature=spec.get('nature')
        if kind in ('nature','expense'):
            qs=Expense.objects.filter(company_id=company_id,status='ACTIVE',competence__range=dates)
            qs=filter_group(qs,'category_snapshot',spec)
            for row in qs:add(row.competence,'Despesa #'+str(row.pk),row.description,row.amount,'agro_expense_detail' if agro else 'expense_detail',row.pk)
        if kind in ('nature','purchase','expense'):
            qs=purchase_items(company_id=company_id).filter(competence__range=dates).select_related('purchase','purchase__supplier')
            qs=filter_group(qs,'snapshot',spec)
            for row in qs:add(row.competence,'Compra '+row.purchase.document,str(row.purchase.supplier)+' · '+row.name_snapshot,row.nonstock_total,'agro_purchase_detail' if agro else 'purchase_detail',row.purchase_id)
        if kind=='inventory' or (kind=='nature' and nature=='OPERATING'):
            for row in selectors.dre_variances(data, company_id=company_id).select_related('operation','product','location'):
                add(row.operation.date,'Movimento #'+str(row.operation_id),str(row.product)+' · '+str(row.location),row.cost_variance,'operation_detail',row.operation_id)
    elif kind=='financial' and spec.get('direction') in ('PAY','RECEIVE'):
        from django.db.models import Q
        direction = spec['direction']
        titles, operations = selectors.financial_sources(data, company_id=company_id)
        for row in titles.filter(category='FINANCIAL', direction=direction):
            add(row.date, 'Título #'+str(row.pk), row.description, row.amount,
                'agro_payment' if agro else 'financial_title', row.pk)
        charges = operations.filter(
            Q(kind='SETTLEMENT', title__direction=direction, interest__gt=0) |
            Q(kind='REVERSAL', reversal_of__kind='SETTLEMENT', reversal_of__title__direction=direction,
              reversal_of__interest__gt=0)).select_related('reversal_of')
        for row in charges:
            reversal = row.kind == 'REVERSAL'
            add(row.date, 'Estorno de juros' if reversal else 'Juros', row.description,
                -row.reversal_of.interest if reversal else row.interest,
                'agro_operation' if agro else 'financial_operation', row.pk)
    else:raise Http404('Origem inválida.')
    return rows


def monthly_lines(data, master=False, *, company_id=1):
    """Calendar columns clipped to the selected period; same historical DRE rules."""
    import calendar
    from datetime import timedelta
    from functools import partial
    from .intercompany import invoices
    docs = {} if data.get('channel') else invoices(company_id)
    read = partial(selectors.dre, company_id=company_id, docs=docs)
    format_lines = partial(lines, company_id=company_id)
    columns, rows = [], []
    start = data['start']
    while start <= data['end']:
        end = min(start.replace(day=calendar.monthrange(start.year, start.month)[1]), data['end'])
        period = {**data, 'start': start, 'end': end}
        report = read(period)
        columns.append({'label': start.strftime('%m/%Y'), 'start': start, 'end': end,
                        'provisional': report['provisional']})
        current = format_lines(report, period, master)
        if not rows:
            rows = [{**line, 'months': []} for line in current]
        for row, cell in zip(rows, current, strict=True):
            row['months'].append(cell)
        start = end + timedelta(days=1)
    total = report if len(columns) == 1 else read(data)
    for row, cell in zip(rows, format_lines(total, data, master), strict=True):
        row.update(value=cell['value'], url=cell['url'])
    return total, columns, rows
