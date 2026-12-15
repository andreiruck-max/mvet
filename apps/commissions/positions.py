"""Installment balances, separate from customer receipts and from the audit trail."""
from collections import defaultdict
from decimal import Decimal

from .netting import match, ZERO

FILTERS = [('pending', 'Somente pendentes'), ('debt', 'A compensar'),
           ('offset', 'Compensadas'), ('paid', 'Pagas'), ('future', 'Futuras'),
           ('reversed', 'Estornadas'), ('all', 'Todas')]
BLOCKS = [('available', 'Comissões disponíveis para pagamento'),
          ('previous', 'Pendências de períodos anteriores'), ('debt', 'A compensar'),
          ('offset', 'Compensações realizadas'), ('future', 'Comissões futuras'),
          ('paid', 'Pagas'), ('reversed', 'Estornadas')]


def prepare(person, events, parts, start, status):
    groups = defaultdict(list)
    balances = defaultdict(list)
    offsets = match(events)
    indexed = {part.pk: part for part in parts}
    person['by_plan'] = defaultdict(Decimal)
    person['by_command'] = defaultdict(Decimal)
    person['prior_paid'] = ZERO
    person['offset_total'] = ZERO

    states = set(dict(BLOCKS)) if status == 'all' else {status}
    if status == 'pending':
        states = {'available', 'previous', 'debt', 'future', 'offset'}
    for e in events:
        balances[e.installment_id].append(e)
        person['by_plan'][e.installment.plan_id] += e.net
        if e.net < ZERO:
            person['by_command'][e.command_id] -= e.net
        if e.date < start:
            person['prior_paid'] += sum((a.amount for a in e.allocations.all()
                                         if start <= a.payment.date <= person['end']), ZERO)
    for credit, debt, value in offsets:
        day = max(credit.date, debt.date)
        if day >= start:
            person['offset_total'] += value
        if day >= start or status in ('offset', 'all'):
            groups['offset'].append((indexed[credit.installment_id], day, value, indexed[debt.installment_id]))

    for part in parts:
        entries = balances[part.pk]
        part.received = sum((e.received for e in entries), ZERO)
        part.paid = sum((e.paid for e in entries), ZERO)
        part.released = sum((e.released for e in entries), ZERO)
        part.sale_balance = person['by_plan'][part.plan_id]
        payment_lines = defaultdict(Decimal)
        for event in entries:
            for allocation in event.allocations.all():
                payment = allocation.payment
                if payment.date <= person['end']:
                    payment_lines[payment] += allocation.amount
        reversed_ids = {pay.reversal_of_id for pay in payment_lines if pay.reversal_of_id}
        for pay, paid in payment_lines.items():
            if pay.reversal_of_id:
                groups['reversed'].append((part, pay.date, paid, None))
            elif pay.pk not in reversed_ids:
                groups['paid'].append((part, pay.date, paid, None))
        for older in (True, False):
            net = [e for e in entries if e.net and (e.date < start) == older]
            if net:
                value = sum((e.net for e in net), ZERO)
                key = 'debt' if value < ZERO else 'previous' if older else 'available'
                groups[key].append((part, net[0].date, value, None))
        if not part.plan.cancelled and part.received < part.amount and part.forecast > part.released:
            groups['future'].append((part, part.due_date, part.forecast - part.released, None))
        for e in entries:
            if e.reversal_of_id or (e.command.kind == 'SALE_STATE' and e.command.after.get('cancelled')):
                groups['reversed'].append((part, e.date, e.released, None))

    person['visible_plans'] = {part.plan_id for key in states for part, *_ in groups[key]}
    person['blocks'] = []
    for key, label in BLOCKS:
        if key not in states:
            continue
        lines = groups[key]
        lines.sort(key=lambda line: (line[1], line[0].pk))
        person['blocks'].append((key, label, lines))
    person['status'] = status
    person['net_previous'] = sum((e.net for e in events if e.date < start), ZERO)
    person['net_month'] = sum((e.net for e in events if e.date >= start), ZERO)
    person['total'] = person['net_month'] + person['net_previous']
    person['available'] = max(person['total'], ZERO)
    person['debt'] = max(-person['total'], ZERO)
