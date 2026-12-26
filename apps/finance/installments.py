"""One sale obligation, independently collectible maturities."""
from copy import copy
from datetime import date
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from apps.inventory.services import number
from .models import FinancialOperation


def plan_for(first, total, extras):
    if len(extras) > 59:
        raise ValidationError('Informe até 60 parcelas.')
    if not extras:
        return []
    previous = first
    balance = total
    plan = []
    for due, value in extras:
        amount = number(value, Decimal('0.01'))
        if due <= previous:
            raise ValidationError('Os vencimentos precisam estar em ordem crescente.')
        previous = due
        balance -= amount
        plan.append({'due':due.isoformat(), 'amount':str(amount)})
    if balance <= 0:
        raise ValidationError('Reserve um valor positivo para a primeira parcela.')
    return [{'due':first.isoformat(), 'amount':str(balance)}, *plan]


def with_receipts(rows):
    return rows.prefetch_related(Prefetch('operations', to_attr='active_receipts',
        queryset=FinancialOperation.objects.filter(company_id=2, kind='SETTLEMENT', reversal=None)
        .only('title_id','receipt_number','principal')))


def breakdown(title):
    if not title.receipt_plan:
        return []
    parts = [dict(number=i, due=date.fromisoformat(p['due']), amount=Decimal(p['amount']), paid=Decimal(0))
             for i, p in enumerate(title.receipt_plan, 1)]
    # Undoing a return that predates registration can increase the principal.
    parts[-1]['amount'] += title.amount - sum(p['amount'] for p in parts)
    operations = getattr(title, 'active_receipts', None)
    if operations is None:
        operations = title.operations.filter(kind='SETTLEMENT', reversal=None)
    for op in operations:
        parts[op.receipt_number - 1]['paid'] += op.principal
    # Preserve existing receipts. Returns reduce the latest unpaid balance first.
    remaining = title.remaining if title.status == 'OPEN' else Decimal(0)
    for part in parts:
        part['balance'] = min(remaining, part['amount'] - part['paid'])
        remaining -= part['balance']
    return parts


def expand(rows, end=None):
    for title in with_receipts(rows):
        if not title.receipt_plan:
            yield title
            continue
        for part in breakdown(title):
            if part['balance'] and (end is None or part['due'] <= end):
                line = copy(title)
                line.term_number = part['number']
                line.due_date = part['due']
                line.forecast_amount = part['balance']
                line.description += f" · parcela {part['number']}/{len(title.receipt_plan)}"
                yield line
