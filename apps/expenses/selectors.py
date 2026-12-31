import calendar
from datetime import timedelta
from decimal import Decimal
from django.db.models import Q, F, Sum, Count
from django.utils import timezone
from .models import Expense


def list_filters(data):
    """Defaults for the operational list/export, not the accrual report or DRE."""
    values = data.copy()
    if 'status' not in values:
        values['status'] = 'pending'
    if 'period' not in values and not values.get('start') and not values.get('end'):
        values['period'] = 'month'
    return values


def period_dates(data):
    start,end=data.get('start'),data.get('end');today=timezone.localdate()
    period=data.get('period')
    if period=='today':start=end=today
    elif period=='yesterday':start=end=today-timedelta(days=1)
    elif period=='week':start=today-timedelta(days=today.weekday());end=start+timedelta(days=6)
    elif period=='month':start=today.replace(day=1);end=today.replace(day=calendar.monthrange(today.year,today.month)[1])
    elif period=='previous_month':end=today.replace(day=1)-timedelta(days=1);start=end.replace(day=1)
    elif period=='year':start=today.replace(month=1,day=1);end=today.replace(month=12,day=31)
    return start,end


def export_query(params, owner, *, accrual=False):
    from urllib.parse import urlencode
    filters = dict(params.items())
    filters.pop('page', None)
    filters.pop('accrual', None)
    if accrual:
        filters['accrual'] = '1'
        filters.setdefault('status', 'active')
        if not params:
            filters['period'] = 'month'
    else:
        filters = list_filters(filters)
    start, end = period_dates(filters)
    filters.update(report_owner=owner, period='', start=start or '', end=end or '')
    return urlencode(filters)


def expenses(data, *, company_id=1):
    rows=Expense.objects.filter(company_id=company_id).select_related('category','title','supplier')
    if data.get('origin') == 'Compra' or data.get('invoice'):
        return rows.none()
    if data.get('origin') in ('Manual','Recorrente'):
        rows=rows.filter(recurrence_of__isnull=data['origin']=='Manual')
    today=timezone.localdate()
    start,end=period_dates(data)
    if start:rows=rows.filter(competence__gte=start)
    if end:rows=rows.filter(competence__lte=end)
    if data.get('q'):rows=rows.filter(Q(description__icontains=data['q'])|Q(counterparty__icontains=data['q'])|Q(supplier__legal_name__icontains=data['q']))
    if data.get('supplier'):rows=rows.filter(supplier=data['supplier'])
    if data.get('category'):
        code=data['category'].code;rows=rows.filter(Q(category__code=code)|Q(category__code__startswith=code+'.'))
    if data.get('cost_center'):rows=rows.filter(cost_center__icontains=data['cost_center'])
    status=data.get('status') or 'active'
    if status=='cancelled':rows=rows.filter(status='CANCELLED')
    elif status!='all':
        rows=rows.filter(status='ACTIVE')
        if status=='paid':rows=rows.filter(title__settled=F('title__amount'))
        elif status in ['pending','overdue']:rows=rows.filter(title__settled__lt=F('title__amount'))
        if status=='overdue':rows=rows.filter(title__due_date__lt=today)
        if status=='unclassified':rows=rows.filter(Q(category__isnull=True)|Q(category_snapshot__nature='NONE'))
        if status=='future':rows=rows.filter(competence__gt=today)
    if status in ('pending', 'overdue'):
        return rows.order_by('title__due_date', '-competence', '-pk')
    return rows.order_by('-competence','-pk')


def expense_report(data, *, company_id=1):
    rows=expenses(data, company_id=company_id).filter(status='ACTIVE').order_by()
    from itertools import chain
    import json
    from .purchase_rows import NATURES, filtered_items, purchase_rows
    totals = dict.fromkeys(NATURES, Decimal(0))
    groups = {}
    manual = rows.values(snapshot=F('category_snapshot')).annotate(value=Sum('amount'), count=Count('pk'))
    period = period_dates(data)
    if data.get('status') in ('paid','pending','overdue'):
        purchases = (dict(snapshot=r.category_snapshot,value=r.amount,count=1) for r in purchase_rows(data,*period,company_id=company_id))
    else:
        purchases = filtered_items(data,*period,company_id=company_id).order_by().values('snapshot').annotate(value=Sum('nonstock_total'),count=Count('pk'))
    for row in chain(manual, purchases):
        snapshot = row['snapshot']
        path = snapshot.get('path', [])
        nature = snapshot.get('nature','NONE')
        if nature == 'UNCLASSIFIED':
            nature = 'NONE'
        key = json.dumps(snapshot,sort_keys=True)
        if key not in groups:
            label = f"{path[-1]['code']} · {path[-1]['name']}" if path else 'A classificar'
            groups[key] = dict(label=label, nature=nature, amount=Decimal(0), count=0,
                               source_kind='expense', snapshot=snapshot)
        groups[key]['amount'] += row['value']
        groups[key]['count'] += row['count']
        totals[nature] += row['value']
    return sorted(groups.values(),key=lambda g:g['label']),totals


def expense_summary(rows):
    """Filtered totals before pagination; principal, not cash including charges."""
    active=Q(status='ACTIVE')
    financial=active & Q(title__status='OPEN')
    remaining=F('title__amount')-F('title__settled')
    return rows.aggregate(
        total=Sum('amount',filter=active,default=Decimal('0')),
        settled=Sum('title__settled',filter=financial,default=Decimal('0')),
        pending=Sum(remaining,filter=financial,default=Decimal('0')),
        overdue=Sum(remaining,filter=financial & Q(title__due_date__lt=timezone.localdate()),default=Decimal('0')),
        noncash=Sum('amount',filter=active & Q(title__isnull=True),default=Decimal('0')),
        cancelled=Sum('amount',filter=Q(status='CANCELLED'),default=Decimal('0')),
    )



def ledger(data, *, company_id=1):
    from datetime import date
    from .purchase_rows import purchase_rows
    rows = list(expenses(data, company_id=company_id))
    for row in rows:
        row.origin = 'Recorrente' if row.recurrence_of_id else 'Manual'
        row.due = row.title.due_date if row.title_id else None
        row.paid = row.title.settled if row.title_id else 0
        row.pending = row.title.remaining if row.title_id and row.status == 'ACTIVE' else 0
        row.situation = ('Cancelada' if row.status == 'CANCELLED' else
                         row.title.display_status if row.title_id else 'Sem movimento financeiro')
    rows.extend(purchase_rows(data, *period_dates(data), company_id=company_id))
    rows.sort(key=lambda r:(r.competence,r.pk), reverse=True)
    if data.get('status') in ('pending','overdue'):
        rows.sort(key=lambda r:r.due or date.max)
    return rows


def ledger_summary(rows):
    today = timezone.localdate()
    totals = dict.fromkeys(('total','settled','pending','overdue','noncash','cancelled'), Decimal(0))
    for row in rows:
        if row.status == 'CANCELLED':
            totals['cancelled'] += row.amount
            continue
        totals['total'] += row.amount
        totals['settled'] += row.paid
        totals['pending'] += row.pending
        totals['overdue'] += row.overdue if row.origin == 'Compra' else row.pending if row.due and row.due < today else 0
        if not row.title_id and not getattr(row,'parts',None):
            totals['noncash'] += row.amount
    return totals
