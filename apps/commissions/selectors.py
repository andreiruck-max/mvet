from calendar import monthrange
from decimal import Decimal
from django.db.models import Q, Prefetch
from .models import CommissionPlan, Payee, Entry, Payment, Allocation
from .services import access, total, ZERO

def payees(actor):
    access(actor)
    people = Payee.objects.filter(company_id=1)
    return people if actor.has_perm('core.manage_commissions') else people.filter(user=actor)

def plans(actor):
    return CommissionPlan.objects.filter(company_id=1,sale__company_id=1,payee__in=payees(actor)).select_related('sale','payee').prefetch_related(
        'sale__items','installments__entries__allocations__payment','installments__entries__command').order_by('sale__date','sale__invoice_number','pk')

def decorate(plan):
    parts=list(plan.installments.all());plan.parts=parts
    plan.released=ZERO;plan.paid=ZERO;plan.received=ZERO;plan.face=ZERO;plan.received_count=0
    for part in parts:
        events=list(part.entries.all())
        part.received=sum((e.received for e in events),ZERO)
        part.released=sum((e.released for e in events),ZERO)
        part.paid=sum((a.amount for e in events for a in e.allocations.all()),ZERO)
        part.pending=part.released-part.paid;part.remaining=part.amount-part.received
        part.last_received=max((e.date for e in events if e.received>0),default=None)
        part.state='Cancelada' if plan.cancelled else 'Recebida' if part.received==part.amount else 'Parcialmente recebida' if part.received else 'Estornada' if any(e.received<0 for e in events) else 'Em aberto'
        plan.released+=part.released;plan.paid+=part.paid;plan.received+=part.received;plan.face+=part.amount
        plan.received_count+=int(part.received==part.amount)
    plan.last_received=max((i.last_received for i in parts if i.last_received),default=None)
    plan.pending=plan.released-plan.paid
    plan.receipt_state='FULL' if plan.received==plan.face else 'PARTIAL' if plan.received else 'OPEN'
    plan.state='CANCELLED' if plan.cancelled else 'NEGATIVE' if plan.pending<0 else 'PAID' if plan.paid and plan.paid>=plan.total else 'PART_PAID' if plan.paid else 'RELEASED' if plan.released==plan.total and plan.total else 'PARTIAL' if plan.released else 'FORECAST'
    plan.state_label=dict([('CANCELLED','Cancelada'),('NEGATIVE','A compensar'),('PAID','Totalmente paga'),('PART_PAID','Parcialmente paga'),('RELEASED','Totalmente liberada'),('PARTIAL','Parcialmente liberada'),('FORECAST','Prevista')])[plan.state]
    plan.face_difference=plan.sale_value-plan.face
    return plan

def filtered(actor,d):
    rows=plans(actor)
    if d.get('payee'):rows=rows.filter(payee=d['payee'])
    if d.get('q'):
        q=d['q'];condition=Q(customer__icontains=q)|Q(sale__invoice_number__icontains=q)
        if q.isdecimal() and len(q)<=18:condition|=Q(sale_id=int(q))
        rows=rows.filter(condition)
    for key,field in [('start','sale__date__gte'),('end','sale__date__lte')]:
        if d.get(key):rows=rows.filter(**{field:d[key]})
    receipt=Entry.objects.filter(received__gt=0)
    if d.get('received_start'):receipt=receipt.filter(date__gte=d['received_start'])
    if d.get('received_end'):receipt=receipt.filter(date__lte=d['received_end'])
    if d.get('received_start') or d.get('received_end'):rows=rows.filter(installments__entries__in=receipt).distinct()
    result=[]
    for plan in rows:
        decorate(plan)
        if d.get('state') and plan.state!=d['state']:continue
        if d.get('receipt') and plan.receipt_state!=d['receipt']:continue
        if d.get('payment')=='PENDING' and plan.pending<=0:continue
        if d.get('payment')=='PAID' and not(plan.paid>0 and plan.pending<=0):continue
        if d.get('payment')=='UNPAID' and plan.paid!=0:continue
        result.append(plan)
    return result

def monthly(actor,month,payee=None, status='pending', *, statement_export=False, group=False):
    if group:
        from apps.accounts.company_context import can_read_group_commissions
        from django.core.exceptions import PermissionDenied
        if not can_read_group_commissions(actor, getattr(actor, '_mvet_company_scope', None)):
            raise PermissionDenied
    else:
        from apps.finance.services import require_payment_context
        require_payment_context(actor, 1)
    start=month.replace(day=1);end=start.replace(day=monthrange(start.year,start.month)[1])
    people=Payee.objects.filter(company_id=1) if group else payees(actor)
    if payee:people=people.filter(pk=payee.pk)
    events=Entry.objects.filter(company_id=1,installment__plan__company_id=1,installment__plan__payee__in=people,date__lte=end).select_related(
        'installment__plan__sale','installment__plan__payee','command').prefetch_related('allocations__payment').order_by('date','pk')
    payments=Payment.objects.filter(company_id=1,payee__in=people,date__range=(start,end))
    from collections import defaultdict
    from .closing import forecast_changes, summarize
    from .positions import prepare
    from .models import Installment
    report = {p.pk: dict(payee=p, payments=[], released=ZERO, paid=ZERO, month_allocated=ZERO,
                         previous=ZERO, pending=ZERO, end=end) for p in people}
    for payment in payments.select_related('command').order_by('date', 'pk'):
        person = report[payment.payee_id]
        person['payments'].append(payment)
        person['paid'] += payment.amount
    by_person = defaultdict(list)
    parts = defaultdict(list)
    installments = Installment.objects.filter(company_id=1, plan__company_id=1, plan__sale__company_id=1, plan__payee__in=people, plan__sale__date__lte=end)
    for item in installments.select_related('plan__sale', 'plan__payee'):
        parts[item.plan.payee_id].append(item)
    detail=[]
    for event in events:
        r=report[event.installment.plan.payee_id]
        by_person[r['payee'].pk].append(event)
        event.paid=sum((a.amount for a in event.allocations.all() if a.payment.date<=end),ZERO)
        # Older immutable events have no snapshot of the sale total.
        event.sale_value = (Decimal(event.terms['sale_value']) if 'sale_value' in event.terms
                            else event.installment.plan.sale_value)
        event.pending=event.released-event.paid
        if event.date>=start:
            r['released'] += event.released
            r['month_allocated'] += event.paid
    show_costs = actor.has_perm('core.view_costs') and actor.has_perm('core.view_margins')
    forecasts = forecast_changes(people, start, end)
    for person_id, row in report.items():
        items = by_person[person_id]
        prepare(row, items, parts[person_id], start, status)
        row['show_partner_costs'] = show_costs and (statement_export or row['payee'].kind == 'PARTNER_PROFIT')
        row['previous'] = row['net_previous']
        row['pending'] = row['net_month']
        summarize(row, items, start, end, row['show_partner_costs'], forecasts[person_id])
    for event in events:
        event.pending = event.net
        if status not in ('pending', 'all'):
            if event.installment.plan_id not in report[event.installment.plan.payee_id]['visible_plans']:
                continue
        if status != 'pending' or event.date >= start or event.pending:
            detail.append(event)
    if statement_export or any(r['payee'].kind == 'PARTNER_PROFIT' for r in report.values()):
        from .partner_statement import closing, receipt_groups, statements
        # A carried debit can be fully absorbed this month without a new entry
        # on its original sale. Keep that sale in the compensation breakdown.
        offset_plans = {debt.plan_id for r in report.values() for key, _, lines in r['blocks']
                        if key == 'offset' for _, day, _, debt in lines if day >= start} if statement_export else set()
        sales = statements(people, events, start, end, show_costs=show_costs,
                           statement_export=statement_export, offset_plans=offset_plans)
        for row in report.values():
            if statement_export or row['payee'].kind == 'PARTNER_PROFIT':
                row['partner_sales'] = sales.get(row['payee'].pk, [])
                row['closing'] = closing(row['partner_sales'])
                if status not in ('pending', 'all'):
                    row['partner_sales'] = [sale for sale in row['partner_sales']
                                            if sale['plan_id'] in row['visible_plans']]
                row['receipt_groups'] = receipt_groups(row['partner_sales'])
    return list(report.values()),detail,start,end
