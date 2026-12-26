"""Reconstruct the monthly settlement from immutable commands and cash dates."""
from collections import defaultdict
from decimal import Decimal
import re

from django.utils import timezone
from .models import Command, CommissionPlan
from .services import ZERO

LABELS = ('Saldo credor anterior', 'Saldo devedor anterior', 'Comissões liberadas no período',
          'Ajustes positivos', 'Ajustes negativos', 'Compensações realizadas',
          'Pagamentos efetuados', 'Saldo líquido a pagar', 'Saldo devedor a transportar')
HEADERS = ['Data da venda', 'Cliente', 'NF', 'Competência original', 'Data do ajuste',
           'Motivo do ajuste', 'Comissão anterior', 'Nova comissão', 'Pago até o ajuste',
           'Diferença liberada', 'Saldo da venda após ajuste']
TAX_HEADERS = ['Alíquota anterior (%)', 'Nova alíquota (%)', 'Diferença de imposto']


def tax_details(command, sale):
    if 'tax_amount' in command.after:
        return [Decimal(value) if value is not None else None for value in
                (command.before.get('tax_rate'), command.after.get('tax_rate'), command.after['tax_delta'],
                 command.before.get('tax_amount'), command.after.get('tax_amount'))]
    # Legacy commands identify the immutable tax revision in their standard reason.
    match = re.fullmatch(r'Alteração da alíquota de imposto período .*; regra \d+, revisão (\d+)\..*', command.reason)
    if match:
        from apps.sales.models import SaleTaxRevision
        row = SaleTaxRevision.objects.filter(sale=sale, change_id=int(match[1])).first()
        if row:
            return [Decimal(s['rate']) if s.get('rate') is not None else None
                    for s in (row.before_snapshot, row.after_snapshot)] + [row.after_amount - row.before_amount, row.before_amount, row.after_amount]
    if 'tax_delta' in command.after:
        return [Decimal(value) if value is not None else None for value in
                (command.before.get('tax_rate'), command.after.get('tax_rate'), command.after['tax_delta'])] + [None, None]
    return [None] * 5


def forecast_changes(people, start, end):
    # A revised forecast before the first receipt produces no financial entry.
    # Read its existing command without writing a zero-value event.
    commands = Command.objects.filter(kind='SALE_VALUES', entries__isnull=True,
                                      created_at__date__range=(start, end),
                                      before__payee_id__in=[person.pk for person in people])
    changes = [cmd for cmd in commands if cmd.before.get('total') != cmd.after.get('total')
               and not cmd.before.get('cancelled')]
    plans = CommissionPlan.objects.filter(payee__in=people, pk__in=[cmd.before['plan_id'] for cmd in changes])
    by_id = plans.select_related('sale').in_bulk()
    result = defaultdict(list)
    for cmd in changes:
        plan = by_id.get(cmd.before['plan_id'])
        if plan:
            result[plan.payee_id].append((cmd, plan))
    return result


def effective_total(snapshot, terms):
    if snapshot.get('cancelled'):
        return ZERO
    value = snapshot.get('total', terms.get('total'))
    return Decimal(value) if value is not None else None


def summarize(person, events, start, end, show_costs, forecasts):
    # Payments may be made in a later month than the credit they consume.
    # Command order resolves same-day payments, corrections and reversals.
    timeline = {}
    for cmd, plan in forecasts:
        timeline[timezone.localdate(cmd.created_at), cmd.pk] = [(cmd, plan, {}), ZERO]
    for event in events:
        key = (event.date, event.command_id)
        movement = timeline.setdefault(key, [(event.command, event.installment.plan, event.terms), ZERO])
        movement[1] += event.released
        for allocation in event.allocations.all():
            payment = allocation.payment
            if payment.date <= end:
                key = (payment.date, payment.command_id)
                paid = timeline.setdefault(key, [None, defaultdict(Decimal)])[1]
                paid[event.installment.plan_id] += allocation.amount

    running = released = positive = negative = ZERO
    paid_by_plan = defaultdict(Decimal)
    plan_balances = defaultdict(Decimal)
    adjustments = []
    person['changes'] = []
    person['change_plans'] = []
    for (day, command_id), (event, movement) in sorted(timeline.items()):
        if event is None:
            for plan_id, amount in movement.items():
                paid_by_plan[plan_id] += amount
                plan_balances[plan_id] -= amount
                running -= amount
            continue
        cmd, plan, terms = event
        plan_balances[plan.pk] += movement
        if day >= start:
            if cmd.kind == 'RECEIVE':
                released += movement
            else:
                positive += max(ZERO, movement)
                negative += min(ZERO, movement)
        if cmd.kind != 'RECEIVE' and (day >= start or person['by_command'].get(command_id)):
            sale = plan.sale
            row = [sale.date, plan.customer or sale.customer_name, sale.invoice_number,
                   sale.date.strftime('%m/%Y'), day, cmd.reason,
                   effective_total(cmd.before, terms), effective_total(cmd.after, terms),
                   paid_by_plan[plan.pk], movement, plan_balances[plan.pk]]
            if show_costs:
                taxes = tax_details(cmd, sale)
                row.extend(taxes[:3])
            person['change_plans'].append(plan.pk)
            person['changes'].append(row + (taxes[3:] if show_costs else []) +
                                     [person['by_command'][cmd.pk]])
            adjustments.append(row)
        running += movement
    opening = running + person['paid'] - released - positive - negative
    values = (max(opening, ZERO), max(-opening, ZERO), released, positive, negative,
              person['offset_total'], person['paid'], max(running, ZERO), max(-running, ZERO))
    person['settlement'] = list(zip(LABELS, values))
    person['adjustment_headers'] = HEADERS + (TAX_HEADERS if show_costs else [])
    person['adjustments'] = adjustments
    person['change_headers'] = person['adjustment_headers'] + (
        ['Imposto anterior', 'Imposto corrigido'] if show_costs else []) + ['Débito em aberto no corte']
