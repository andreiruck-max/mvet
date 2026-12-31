"""Documentary projections of the immutable ledger, never used for posting."""
from collections import defaultdict
from decimal import Decimal as D, localcontext
import json
from copy import deepcopy

from django.conf import settings
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import Q, Sum, Count, Max
from django.utils import timezone

from apps.core.models import Company, AuditLog
from apps.core.services import require
from apps.products.models import Product
from apps.purchases.models import PurchaseItem
from .models import (InventoryReconciliation, InventorySnapshot, OpeningImport,
                     StockBalance, StockLocation, StockMovement)
from .services import domain_lock, quant, _fingerprint

ZERO = D(0)


def check_day(day, company):
    if day > timezone.localdate():
        raise ValidationError('Data futura. Escolha uma data até hoje.')
    if day < company.cutover_date:
        raise ValidationError(f'Antes do corte de {company.cutover_date:%d/%m/%Y} não há histórico confiável.')


def fiscal_codes(day, owner):
    codes = defaultdict(set)
    items = PurchaseItem.objects.filter(purchase__company_id=owner, moves_stock=True, purchase__received_date__lte=day,
                                        product_id__isnull=False).exclude(ncm='')
    for pid, code in items.order_by().values_list('product_id','ncm').distinct():
        codes[pid].add(code)
    return codes


def line(product, location, q, v, count, costs, alerts):
    row = dict(product, location=location, quantity=q, count=count, alerts=sorted(set(alerts)))
    if q < 0:
        row['alerts'].append('Estoque negativo')
    if costs:
        row.update(value=v, cost=quant(v/q) if q else None)
        if q and not v:
            row['alerts'].append('Custo zerado')
        if (not q and v) or q*v < 0:
            row['alerts'].append('Quantidade e valor incompatíveis')
    return row


def selected(row, signs):
    q = row['quantity']
    return ('positive' if q > 0 else 'negative' if q < 0 else 'zero') in signs


def reconcile(day, totals, costs, location, owner):
    warnings = []
    for record in InventoryReconciliation.objects.filter(company_id=owner, base_date=day):
        for loc in record.report.get('locations', []):
            name = loc['name']
            if location and location != name:
                continue
            q,v = totals[name]
            prefix = f"Contagem #{record.pk} · {name}"
            if not loc.get('complete'):
                warnings.append(prefix + ' parcial. Confira os itens no documento original.')
            elif q != D(loc['quantity']) or (costs and v != D(loc['value'])):
                warnings.append(prefix + ' diverge do livro. Confira os ajustes registrados depois da data-base.')
            elif record.report.get('changes'):
                warnings.append(prefix + ' com ajustes. Confira os itens mesmo com totais iguais.')
    return warnings


def access(actor):
    from apps.accounts.company_access import has_company_permission
    from apps.accounts.company_context import resolve_scope
    scope = getattr(actor, '_mvet_company_scope', None)
    if not scope:
        require(actor, 'core.view_stock')
        return 1, actor.has_perm('core.view_costs'), actor.has_perm('core.export_stock')
    owner = None if scope.group else scope.company_ids[0]
    ids = (1, 2) if scope.group else (owner,)
    if scope.company_ids != ids or resolve_scope(actor, 'group' if scope.group else str(owner)) != scope:
        raise PermissionDenied
    if scope.group:
        # Legacy Mercadovet grants are evaluated outside the group backend
        # only after rechecking access to both companies.
        from django.contrib.auth import get_user_model
        actor = get_user_model().objects.get(pk=actor.pk)
    def allowed(code):
        return all(has_company_permission(actor, pk, 'core.' + code) for pk in ids)
    if not allowed('view_stock'):
        raise PermissionDenied
    return owner, allowed('view_costs'), allowed('export_stock')


@transaction.atomic
def position(actor, filters, save=False):
    owner, costs, export = access(actor)
    if save and not (actor.is_superuser and costs and export):
        raise PermissionDenied
    domain_lock()
    ids = (owner,) if owner else (1, 2)
    companies = list(Company.objects.filter(pk__in=ids).order_by('pk'))
    day = filters['day']
    for company in companies:
        check_day(day, company)
    with localcontext() as precision:
        precision.prec = 48
        if owner:
            data = reconstruct(companies[0], filters, costs)
        else:
            from .history_group import consolidate
            data = consolidate(companies, filters, costs)
    data.update(owner=owner, method=2)
    if save:
        version = (InventorySnapshot.objects.filter(company_id=owner,day=day).aggregate(n=Max('version'))['n'] or 0)+1
        data.update(version=version, author=actor.get_username(),
            movements=list(StockMovement.objects.filter(company_id__in=ids,operation__date__lte=day)
                           .order_by('pk').values_list('pk','company_id','operation_id','operation__date','operation__created_at')),
            imports=list(OpeningImport.objects.filter(company_id__in=ids).order_by('pk').values_list('pk','digest')))
        payload = json.loads(json.dumps(data, default=str))
        return InventorySnapshot.objects.create(company_id=owner, legacy=False,day=day,version=version,actor=actor,
            generated=data['generated'],digest=_fingerprint(payload),payload=payload)
    return data


def reconstruct(company, f, costs, *, allow_empty=False):
    day = f['day']
    moves = StockMovement.objects.filter(company_id=company.pk).order_by()
    opening = moves.filter(operation__kind='OPENING',operation__date=company.cutover_date).exists()
    warnings = []
    if not opening and company.pk == 1:
        if not allow_empty and not moves.filter(operation__date__lte=day).exists():
            raise ValidationError('Sem abertura verificável ou movimentos até esta data. Posição indisponível.')
        warnings.append('Sem abertura verificável no corte. Histórico possivelmente incompleto.')
    cutoff = Q(operation__date__lte=day)
    sums = moves.values('product_id','location_id').annotate(
        q=Sum('quantity',filter=cutoff,default=ZERO), v=Sum('value',filter=cutoff,default=ZERO),
        later_q=Sum('quantity',filter=~cutoff,default=ZERO), later_v=Sum('value',filter=~cutoff,default=ZERO),
        n=Count('pk',filter=cutoff))
    balances = {(p,l):(q,v,a) for p,l,q,v,a in StockBalance.objects.filter(company_id=company.pk).values_list(
        'product_id','location_id','quantity','value','average_cost')}
    locations = dict(StockLocation.objects.values_list('pk','name'))
    ledger = defaultdict(dict)
    totals = defaultdict(lambda:[ZERO,ZERO])
    for s in sums:
        pid,lid = s['product_id'],s['location_id']
        q,v = s['q'],s['v']
        actual = balances.pop((pid,lid),None)
        aq,av,avg = actual or (ZERO,ZERO,ZERO)
        issues = []
        if actual is None or aq-s['later_q'] != q or (costs and (
                av-s['later_v'] != v or (aq and quant(av/aq) != avg))):
            issues.append('Histórico incompleto ou divergente do saldo por depósito')
        if s['n'] or issues:
            ledger[pid][lid] = (q,v,s['n'],issues)
        totals[locations[lid]][0] += q
        totals[locations[lid]][1] += v
    for (pid,lid),(q,v,_) in balances.items():
        if q or (costs and v):
            ledger[pid][lid] = (ZERO,ZERO,0,['Saldo sem movimentos verificáveis'])
    if any(q < 0 for items in ledger.values() for q,_,_,_ in items.values()) and company.pk == 2:
        warnings.append('Estoque negativo da MVet Agro. Verifique custo provisório e regularização pendente.')
    if any(issues for items in ledger.values() for _,_,_,issues in items.values()):
        warnings.append('Há saldos sem correspondência no livro. Confira por depósito antes de enviar à contabilidade.')
    warnings.extend(reconcile(day,totals,costs,locations.get(f.get('location')),company.pk))
    products = Product.objects.filter(kind='SIMPLE').order_by('sku')
    for key, lookup in [('sku','sku__iexact'),('name','name__icontains'),('brand','brand_id'),('category','category_id')]:
        if f.get(key):
            products = products.filter(**{lookup:f[key]})
    codes = fiscal_codes(day, company.pk)
    created = set(AuditLog.objects.filter(entity=Product._meta.label,operation='create_product',
                  occurred_at__date__lte=day).values_list('entity_id',flat=True))
    detail, summary = [], []
    signs = f['signs']
    today = timezone.localdate()
    for p in products:
        if p.pk not in ledger and str(p.pk) not in created and not (day==today and 'zero' in signs):
            continue
        available = codes[p.pk]
        if f.get('ncm') and f['ncm'] not in available:
            continue
        ncm = next(iter(available)) if len(available)==1 else ''
        common = [] if ncm else ['NCM conflitante' if available else 'NCM ausente']
        base = dict(owner=company.pk,active=p.active,id=p.pk,sku=p.sku,name=p.name,unit=p.unit,ncm=ncm)
        rows = []
        for lid in ([f['location']] if f.get('location') else locations):
            q,v,n,issues = ledger[p.pk].get(lid,(ZERO,ZERO,0,[]))
            row = line(base,locations[lid],q,v,n,costs,common+issues)
            if f['mode']=='detail' and not selected(row, signs) and not issues and not (not q and costs and v):
                continue
            if not q and not (costs and v) and not issues and 'zero' not in signs:
                continue
            row['location_id'] = lid
            rows.append(row)
        if not rows:
            continue
        alerts = common.copy()
        for r in rows:
            alerts.extend(r['location']+' · '+a for a in r['alerts'] if a not in common)
        total = line(base,'Consolidado',sum(r['quantity'] for r in rows),
                     sum(r.get('value',ZERO) for r in rows),sum(r['count'] for r in rows),costs,alerts)
        if f['mode']=='summary' and not selected(total,signs) and not (
                not total['quantity'] and any(r['quantity'] or r.get('value') or r['alerts']!=common for r in rows)):
            continue
        summary.append(total)
        detail.extend(rows)
    negative = {r['id'] for r in detail if r['quantity']<0}
    labels = {'positive':'positivo','negative':'negativo','zero':'zerado'}
    scope = [locations.get(f.get('location'),'Todos os depósitos'),
             'Por depósito' if f['mode']=='detail' else 'Consolidado',
             ', '.join(labels[k] for k in signs)]
    for key,label in [('sku','SKU'),('name','Produto'),('brand','Marca nº'),('category','Categoria nº'),('ncm','NCM')]:
        if f.get(key):
            scope.append(f'{label} {f[key]}')
    data = dict(scope=' · '.join(scope),company=company.name,cnpj=company.cnpj or (settings.BLING_ISSUER_CNPJ if company.pk==1 else '') or 'Não informado',
                generated=timezone.localtime(), filters=f, day=day, cutover=company.cutover_date,
                costs=costs, quantity=sum((r["quantity"] for r in detail),ZERO), summary=summary, detail=detail, warnings=warnings,
                skus=len({r['id'] for r in detail if r['quantity']}), negative=len(negative),
                issues=sum(bool(r['alerts']) for r in summary), method=1)
    if costs:
        by_location = defaultdict(D)
        for r in detail:
            by_location[r['location']] += r['value']
        data.update(positive=sum((r['value'] for r in detail if r['quantity']>0),ZERO),
                    losses=sum((r['value'] for r in detail if r['quantity']<0),ZERO),
                    net=sum(by_location.values(),ZERO), deposits=dict(by_location))
    return data


def restore(snapshot, actor):
    owner, costs, _ = access(actor)
    if not costs or snapshot.company_id != owner:
        raise PermissionDenied
    d = deepcopy(snapshot.payload)
    if (_fingerprint(d)!=snapshot.digest or d.get('owner',1)!=owner
            or str(snapshot.day)!=d['day'] or snapshot.version!=d['version']):
        raise ValidationError('Falha na verificação de integridade da posição salva.')
    from datetime import datetime
    d['day'],d['generated'],d['digest'] = snapshot.day,datetime.fromisoformat(d['generated']),snapshot.digest
    for key in ('positive','losses','net'):
        d[key] = D(d[key])
    d['deposits'] = {k:D(v) for k,v in d['deposits'].items()}
    for key in ('gross','elimination','primary','agro','adjustment','quantity'):
        if key in d:
            d[key] = D(d[key])
    for row in d['summary']+d['detail']+d.get('owners',[])+d.get('cells',[])+d.get('eliminations',[]):
        for key in ('quantity','cost','value','spread','gross'):
            if row.get(key) is not None:
                row[key] = D(row[key])
    return d
