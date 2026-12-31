"""Economic and physical inventory derived from owner ledgers and the DRE trace."""
from collections import defaultdict
from decimal import Decimal

from apps.reporting.intercompany import invoices, trace
from .history import line, selected, reconstruct, ZERO
from django.db.models import F, Q, Sum
from apps.products.models import Product
from apps.purchases.models import GroupInvoiceDocument
from .models import StockMovement

LABELS = {1: 'Mercadovet', 2: 'MVet Agro'}


def aggregate(rows, keys, costs, economic):
    buckets = defaultdict(list)
    for row in rows:
        buckets[tuple(row[k] for k in keys)].append(row)
    result = []
    for bucket in buckets.values():
        first = bucket[0]
        base = {key: first[key] for key in ('id','sku','name','unit','active')}
        codes = {r['ncm'] for r in bucket if r['ncm']}
        base['ncm'] = next(iter(codes)) if len(codes)==1 else ''
        warnings = [a for r in bucket for a in r['alerts']]
        if len(codes)>1:
            warnings.append('NCM conflitante')
        if 'owner' in keys:
            base.update(owner=first['owner'], holder=first['holder'])
        location = 'Consolidado'
        if 'location_id' in keys:
            base['location_id'] = first['location_id']
            location = first['location']
        gross = sum((r.get('value',ZERO) for r in bucket), ZERO)
        spread = sum((r.get('spread',ZERO) for r in bucket), ZERO) if economic else ZERO
        row = line(base,location,sum(r['quantity'] for r in bucket),gross-spread,
                   sum(r['count'] for r in bucket),costs,warnings)
        if costs and economic:
            row.update(spread=spread,gross=gross)
        result.append(row)
    return sorted(result,key=lambda r:(r['sku'],r.get('owner',0),r.get('location_id',0)))


def consolidate(companies, filters, costs):
    day = filters['day']
    args = dict(filters, mode='detail', signs=['positive','negative','zero'])
    reports = [reconstruct(c,args,costs,allow_empty=True) for c in companies]
    result = reports[0].copy()
    docs = invoices(cutoff=day)
    ledger = trace(docs,cutoff=day) if costs else None
    warnings = [LABELS[c.pk]+' · '+w for c,d in zip(companies,reports) for w in d['warnings']]
    if ledger:
        warnings.extend(sorted(ledger.warnings))
    for doc in docs.values():
        if not doc.complete or doc.tax is None:
            warnings.append(f'NF {doc.number} · conferir conciliação interempresa e eliminação interna.')
        for out, inc, _ in doc.legs:
            if out.company_id == inc.company_id or out.product_id != inc.product_id or out.quantity != -inc.quantity:
                warnings.append(f'NF {doc.number} · divergência física entre titularidades #{out.pk} e #{inc.pk}.')
    observed = {pk for doc in docs.values() for out,inc,_ in doc.legs for pk in (out.pk,inc.pk)}
    pending = GroupInvoiceDocument.objects.filter(
        Q(transfer=None) | Q(transfer__incoming__date__gt=day), evidence__date__lte=day.isoformat())
    for pk, number in pending.values_list('pk','evidence__number'):
        warnings.append(f'NF {number} · documento #{pk} pendente de transferência e conciliação.')
    # Compare the independent aggregate maintained by _apply to the unfiltered
    # owner books. Rolling both back by later movements preserves this delta.
    totals = StockMovement.objects.filter(company_id__in=[1,2]).order_by().values(
        'product_id').annotate(q=Sum('quantity'),v=Sum('value'))
    book = {s['product_id']:(s['q'],s['v']) for s in totals}
    for pk, sku, quantity, value in Product.objects.filter(kind='SIMPLE').values_list('pk','sku','quantity','value'):
        q, v = book.get(pk,(ZERO,ZERO))
        if q != quantity:
            cause = 'titularidade ausente' if quantity and not q else 'conferir titularidade ausente ou duplicada'
            warnings.append(f'{sku} · estoque físico diverge da soma dos livros. {cause}.')
        if costs and v != value:
            warnings.append(f'{sku} · valor patrimonial diverge da soma das titularidades antes das eliminações.')
    inconsistent = StockMovement.objects.filter(operation__date__lte=day).exclude(
        company_id__in=[1,2],company_id=F('operation__company_id'))
    for pk in inconsistent.values_list('pk',flat=True):
        warnings.append(f'Movimento #{pk} · titularidade ausente ou divergente da operação.')
    unmatched = StockMovement.objects.filter(operation__kind__in=['SUPPLY_ISSUE','SUPPLY_RECEIPT'],
        operation__date__lte=day).filter(Q(operation__reversal=None)|Q(operation__reversal__date__gt=day)).exclude(pk__in=observed)
    for pk in unmatched.values_list('pk',flat=True):
        warnings.append(f'Movimento #{pk} · fornecimento sem par ativo. Conferir cancelamento e titularidade.')
    cells = []
    for company,data in zip(companies,reports):
        for row in data['detail']:
            row['holder'] = LABELS[company.pk]
            if costs:
                row['spread'] = ledger.balances.get((company.pk,row['id'],row['location_id']), ZERO)
            if row['quantity'] < 0:
                row['alerts'].append(row['holder']+' · saldo negativo, custo provisório. Conferir regularização.')
            if row['quantity'] or row.get('value') or row.get('spread') or 'zero' in filters['signs'] or any(
                    not a.startswith('NCM') for a in row['alerts']):
                cells.append(row)
    mode = filters['mode']
    keys = ['id'] + (['owner'] if mode in ('owners','cells') else []) + (['location_id'] if mode in ('detail','cells') else [])
    visible = {tuple(row[k] for k in keys) for row in aggregate(cells,keys,costs,True)
               if selected(row,filters['signs']) or (not row['quantity'] and (row.get('value') or
                   any('saldo negativo' in a or 'divergente' in a or 'sem movimentos' in a for a in row['alerts'])))}
    cells = [row for row in cells if tuple(row[k] for k in keys) in visible]
    detail = aggregate(cells,['id','location_id'],costs,True)
    summary = aggregate(cells,['id'],costs,True)
    owners = aggregate(cells,['id','owner'],costs,False)
    result.update(company='Grupo MVet · Relatório gerencial consolidado',
        cnpj=' · '.join(c.name+' '+(c.cnpj or 'CNPJ não informado') for c in companies),
        filters=filters,scope=reports[0]['scope'].split(' · ')[0]+' · '+dict(
            summary='SKU',owners='SKU e empresa',detail='SKU e depósito',cells='SKU, empresa e depósito')[mode]
            +' · '+', '.join({'positive':'positivo','negative':'negativo','zero':'zerado'}[s] for s in filters['signs'])
            +''.join(' · '+k+' '+str(filters[k]) for k in ('sku','name','brand','category','ncm') if filters.get(k)),
        summary=summary,detail=detail,cells=cells,owners=owners,warnings=warnings,
        quantity=sum((r['quantity'] for r in cells),ZERO),skus=len({r['id'] for r in cells if r['quantity']}),
        negative=len({r['id'] for r in cells if r['quantity']<0}),issues=sum(bool(r['alerts']) for r in summary))
    if costs:
        result['sources'] = [dict(key=d.key, seller=d.seller, day=d.day, review=d.review.pk if d.review else None,
                                  legs=[(out.pk, inc.pk) for out,inc,_ in d.legs]) for d in docs.values()]
        deposits = defaultdict(Decimal)
        for row in detail:
            deposits[row['location']] += row['value']
        gross = sum((r['value'] for r in cells), ZERO)
        net = sum(deposits.values(),ZERO)
        result.update(gross=gross,primary=sum((r['value'] for r in cells if r['owner']==1),ZERO),
            agro=sum((r['value'] for r in cells if r['owner']==2),ZERO),net=net,elimination=net-gross,
            adjustment=ZERO, deposits=dict(deposits),eliminations=[r for r in cells if r['spread']],
            positive=sum((max(r['value'],ZERO) for r in detail),ZERO),
            losses=sum((min(r['value'],ZERO) for r in detail),ZERO))
    return result
