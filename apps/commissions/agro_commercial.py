"""Read the Agro ledger at the statement cutoff. Never allocate partner payments to invented invoices."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal as D

from django.db.models import Q
from django.utils import timezone

from apps.finance.models import FinancialOperation
from apps.sales.models import SaleCorrection, SaleCostRevision, SaleRecovery, SaleTaxRevision
from .agro import effective_terms, release
from .agro_closing import as_of
from .partner_statement import closing
from .services import ZERO, rounded
from .statements import Section, future


def restore_economics(contracts, partner, end):
    """Undo later changes by field, including tax and cost changes without a commission adjustment."""
    scope = dict(company_id=2, sale__company_id=2, sale__agro_plan__rule__partner=partner)
    sales = {sale.pk: sale for sale, _, _ in contracts}
    first = {}

    def restore(pk, when, field, value):
        if pk in sales and ((pk, field) not in first or when < first[pk, field]):
            first[pk, field] = when
            setattr(sales[pk], field, value)

    for pk, stamp, before, after in SaleCorrection.objects.filter(**scope, created_at__date__gt=end).order_by(
            'pk').values_list('sale_id', 'created_at', 'before', 'after'):
        for field in ('shipping_paid', 'fees', 'other_costs', 'difal', 'tax_amount'):
            if D(before[field]) != D(after[field]):
                restore(pk, stamp, field, D(before[field]))
    for pk, stamp, amount in SaleTaxRevision.objects.filter(**scope, change__created_at__date__gt=end).order_by('pk').values_list(
            'sale_id', 'change__created_at', 'before_amount'):
        restore(pk, stamp, 'tax_amount', amount)
    for pk, stamp, amount in SaleCostRevision.objects.filter(**scope, created_at__date__gt=end).order_by('pk').values_list(
            'sale_id', 'created_at', 'before_adjustment'):
        restore(pk, stamp, 'cmv_adjustment', amount)
    for row in SaleRecovery.objects.filter(**scope, created_at__date__gt=end).order_by('pk'):
        restore(row.sale_id, row.created_at, 'fees', row.before_fees)
        stamp = row.cancellation_snapshot.get('at')
        if stamp and timezone.localdate(datetime.fromisoformat(stamp)) <= end and row.sale_id in sales:
            sales[row.sale_id].status = 'CANCELLED'


def contracts_at(partner, end):
    contracts = []
    as_of(partner, end, contracts=contracts)
    restore_economics(contracts, partner, end)
    return contracts


def movements(partner, month, end):
    days = defaultdict(lambda: defaultdict(D))
    operations = FinancialOperation.objects.filter(company_id=2, title__company_id=2, title__source='sale',
        title__sale__company_id=2, title__sale__agro_plan__rule__partner=partner, kind='SETTLEMENT',
        status='POSTED', date__lte=end, created_at__date__lte=end).filter(
            Q(date__gte=month) | Q(created_at__date__gte=month) |
            Q(reversal__date__gte=month) | Q(reversal__created_at__date__gte=month)
        ).select_related('title', 'reversal')
    for op in operations.iterator(chunk_size=500):
        start = max(op.date, timezone.localdate(op.created_at))
        undo = getattr(op, 'reversal', None)
        if start >= month:
            days[op.title.sale_id][start] += op.principal
        if undo:
            stop = max(start, undo.date, timezone.localdate(undo.created_at))
            if month <= stop <= end:
                days[op.title.sale_id][stop] -= op.principal
    return days


def projection(contracts, month, days):
    for sale, rule, received in contracts:
        face = sale.products_amount - sale.discount + sale.shipping_received
        active = sale.status == 'CONFIRMED'
        parts = []
        cumulative = ZERO
        for n, (due, value) in enumerate(effective_terms(sale, rule.terms), 1):
            start = cumulative
            cumulative += value
            left = max(ZERO, cumulative - max(start, received)) if active else ZERO
            forecast = ZERO
            if left:
                forecast = (release(sale, cumulative, rule.basis, terms=rule.terms)
                            - release(sale, cumulative-left, rule.basis, terms=rule.terms))
            parts.append(dict(number=n, due=due, remaining=left, forecast=forecast, released=ZERO,
                              start=start, stop=cumulative))
        flow = days.get(sale.pk, {})
        yield dict(invoice=sale.invoice_number or sale.reference, customer=sale.customer_name,
            date=sale.date, count=len(parts), parts=parts, sale=sale, rule=rule, days=flow,
            in_period=sale.date >= month, cancelled=not active, value=face, forecast=sale.commission,
            month_received=sum(flow.values(), ZERO), month_released=ZERO, received=received,
            outstanding=max(ZERO, face-received) if active else ZERO)


def forecast(partner, end, detailed, *, sales=None):
    if sales is None:
        sales = {s['sale'].pk: s for s in projection(contracts_at(partner, end), end, {})}
    yield from future(sales, end, detailed)


def receipt_lines(row):
    sale, rule = row['sale'], row['rule']
    last = row['received'] - row['month_received']
    for day, amount in sorted(row['days'].items()):
        if not amount:
            continue
        current = last + amount
        low, high = sorted((last, current))
        sign = 1 if amount > 0 else -1
        # A return can leave customer credit above the current face. Show that principal once.
        ranges = [(p['number'], max(low, p['start']), min(high, p['stop'])) for p in row['parts']]
        tail = row['parts'][-1]['stop'] if row['parts'] else ZERO
        if high > tail:
            ranges.append((None, max(low, tail), high))
        for n, start, stop in ranges:
            if stop <= start:
                continue
            credit = (release(sale, stop, rule.basis, terms=rule.terms)
                      - release(sale, start, rule.basis, terms=rule.terms))
            label = f"{n}/{row['count']}" if n else 'Crédito'
            yield day, label, sign*(stop-start), sign*credit
        last = current


def receipts(sales, detailed, costs):
    headers = ['NF / venda', 'Cliente', 'Venda', 'Receb.' if detailed else 'Último mov.']
    widths = [63, 138, 58, 58]
    if detailed:
        headers.append('Parc.')
        widths.append(44)
    headers.append('Venda total')
    widths.append(66)
    if costs:
        headers += ['Custos NF', 'Impostos NF', 'Lucro / base']
        widths += [63, 63, 66]
    headers += ['Recebido no mês', 'Comissão revista']
    widths += [75, 78]
    lines = []
    for row in sales.values():
        entries = list(receipt_lines(row))
        if not entries:
            continue
        row['month_released'] = sum(e[3] for e in entries)
        if not detailed:
            entries = [(entries[-1][0], '', row['month_received'], row['month_released'])]
        for day, label, amount, credit in entries:
            lines.append((day, row, label, amount, credit))
    seen = set()
    rows = []
    for day, row, label, amount, credit in sorted(lines, key=lambda e: e[0]):
        sale = row['sale']
        economic = [row['value']]
        if costs:
            economic.extend([rounded(sale.effective_cmv + sale.shipping_paid + sale.fees + sale.other_costs
                                     + sale.extra_costs_total), sale.tax_amount + sale.difal,
                             rounded(sale.contribution + sale.commission) if row['rule'].basis == 'PROFIT'
                             else sale.products_amount-sale.discount])
        if sale.pk in seen:
            economic = [None] * len(economic)
        seen.add(sale.pk)
        rows.append([row['invoice'], row['customer'], sale.date, day] + ([label] if detailed else [])
                    + economic + [amount, credit])
    if rows:
        rows.append(['Total'] + [None]*(len(headers)-3) + [sum(r[-2] for r in rows), sum(r[-1] for r in rows)])
    return Section('Recebimentos do período', headers, rows, widths,
        'Valores da venda exibidos uma vez. A comissão usa as condições do fechamento. '
        'Pagamentos e compensações são apurados por parceiro.')


def commercial(partner, month, end):
    sales = {s['sale'].pk: s for s in projection(contracts_at(partner, end), month, movements(partner, month, end))}
    return sales, Section('Indicadores comerciais', ['Indicador', 'Valor'], closing(sales.values())[:4], [3, 1])
