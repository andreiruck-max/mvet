"""Monthly partner statement. Forecasts describe the current contract; cash entitlements use the reporting cutoff."""
from decimal import Decimal

from django.db.models import Exists, F, OuterRef, Q, Sum
from django.utils.formats import number_format

from apps.reporting.datasets import Dataset
from .models import CommissionPlan, Installment
from .services import rounded

ZERO = Decimal('0.00')
NOTES = ('Vendido e comissão total usam as vendas ativas do mês. Recebido soma os recebimentos '
         'líquidos registrados no mês, inclusive de vendas anteriores. A receber dos clientes é o '
         'saldo das parcelas em aberto no fechamento, pelo cronograma vigente na emissão.')
TOTAL_COLUMNS = (
    ('sold', 'Total vendido no período'),
    ('received', 'Recebido no período'),
    ('outstanding', 'A receber dos clientes'),
    ('commission', 'Comissão total das vendas do período'),
)


def statements(people, events, start, end, *, show_costs):
    """people is the authorized monthly payee queryset, including the selected payee filter."""
    partners = people.filter(kind='PARTNER_PROFIT')
    movement_plans = set()
    balances = {}
    for event in events:
        installment = event.installment
        if installment.plan.payee.kind != 'PARTNER_PROFIT':
            continue
        balance = balances.setdefault(installment.pk, dict(received=ZERO, month_received=ZERO, released=ZERO, paid=ZERO))
        balance['received'] += event.received
        if event.date >= start:
            balance['month_received'] += event.received
        balance['released'] += event.released
        balance['paid'] += event.paid
        if event.date >= start or event.pending or any(
                start <= a.payment.date <= end for a in event.allocations.all()):
            movement_plans.add(installment.plan_id)

    open_parts = Installment.objects.filter(plan_id=OuterRef('pk')).annotate(
        received_to_cutoff=Sum('entries__received', filter=Q(entries__date__lte=end), default=ZERO)
    ).filter(received_to_cutoff__lt=F('amount'))
    plans = CommissionPlan.objects.filter(payee__in=partners, basis='PROFIT', sale__date__lte=end).filter(
        Q(sale__date__gte=start) | Q(pk__in=movement_plans) | (Q(cancelled=False) & Exists(open_parts))).select_related(
        'sale','payee').prefetch_related('sale__items','installments').order_by('-sale__date','-sale_id')
    result = {}
    for plan in plans:
        sale = plan.sale
        parts = []
        full_count = partial_count = 0
        for item in plan.installments.all():
            balance = balances.get(item.pk, dict(received=ZERO, month_received=ZERO, released=ZERO, paid=ZERO))
            received = balance['received']
            full_count += int(received >= item.amount)
            partial_count += int(0 < received < item.amount)
            state = 'Recebida' if received >= item.amount else 'Parcial' if received else 'Em aberto'
            parts.append(dict(number=item.number, due=item.due_date, amount=item.amount,
                state=state, forecast=ZERO if plan.cancelled else item.forecast,
                pending=balance['released']-balance['paid'], **balance))

        row = dict(in_period=sale.date >= start, plan_id=plan.pk, reference=sale.reference, date=sale.date, customer=plan.customer or sale.customer_name,
            products='\n'.join(f'{number_format(item.quantity.normalize())} × {item.name_snapshot}'
                               for item in sale.items.all()), value=plan.sale_value,
            base=plan.base, rate=plan.rate, manual=plan.override_total is not None,
            cancelled=plan.cancelled, forecast=ZERO if plan.cancelled else plan.total,
            count=len(parts), full=full_count, partial=partial_count, parts=parts,
            month_received=sum((part['month_received'] for part in parts), ZERO),
            outstanding=ZERO if plan.cancelled else sum((part['amount'] - part['received'] for part in parts), ZERO),
            released=sum((part['released'] for part in parts), ZERO),
            paid=sum((part['paid'] for part in parts), ZERO),
            pending=sum((part['pending'] for part in parts), ZERO))
        row['receipt_progress'] = receipt_progress(row)
        if show_costs:
            row.update(costs=sale.effective_cmv + sale.shipping_paid + sale.fees + sale.other_costs + sale.extra_costs_total,
                       tax=sale.tax_amount + sale.difal, profit=rounded(sale.contribution + sale.commission))
        result.setdefault(plan.payee_id, []).append(row)
    return result


def receipt_groups(sales):
    # The selector already orders by sale date descending, then by sale ID.
    groups = {label: [] for label in ('Recebidas', 'A receber', 'Canceladas')}
    for sale in sales:
        if sale['cancelled']:
            label = 'Canceladas'
        elif sale['full'] and sale['full'] == sale['count']:
            label = 'Recebidas'
        else:
            label = 'A receber'
        groups[label].append(sale)
    return [(label, rows) for label, rows in groups.items() if rows]


def receipt_progress(sale):
    progress = f"{sale['full']} de {sale['count']}"
    if not sale['cancelled'] and sale['full'] < sale['count'] and (sale['full'] or sale['partial']):
        return f'{progress} · Parcial'
    return progress


def closing(sales):
    active_month = [sale for sale in sales if sale['in_period'] and not sale['cancelled']]
    totals = {
        'sold': sum((sale['value'] for sale in active_month), ZERO),
        'received': sum((sale['month_received'] for sale in sales), ZERO),
        'outstanding': sum((sale['outstanding'] for sale in sales), ZERO),
        'commission': sum((sale['forecast'] for sale in active_month), ZERO),
    }
    return [(label, totals[key]) for key, label in TOTAL_COLUMNS]


def datasets(partners, start, end):
    notes = f'Apuração de {start:%d/%m/%Y} a {end:%d/%m/%Y}. {NOTES}'
    rows, parts, totals = [], [], []
    show_costs = any(person['show_partner_costs'] for person in partners)
    sale_headers = ['Parceiro', 'Data', 'Venda', 'Cliente', 'Produtos', 'Valor da venda']
    if show_costs:
        sale_headers += ['Custos', 'Impostos', 'Lucro antes da comissão']
    sale_headers += ['Base da comissão', 'Comissão total', 'Parcelas recebidas', 'Recebido no período',
                     'A receber dos clientes', 'Comissão a receber', 'Situação da venda']
    for person in partners:
        name = str(person['payee'])
        totals.append([name, *(value for _, value in person['closing']), person['total']])
        for label, group in person['receipt_groups']:
            for sale in group:
                identity = [name, sale['date'], sale['reference'], sale['customer']]
                values = [*identity, sale['products'], sale['value']]
                if show_costs:
                    values.extend(sale.get(k) for k in ('costs', 'tax', 'profit'))
                rows.append([*values, sale['base'], sale['forecast'], sale['receipt_progress'],
                             sale['month_received'], sale['outstanding'], sale['pending'], label])
                for part in sale['parts']:
                    parts.append([*identity, part['number'], part['due'], part['amount'], part['received'],
                                  part['state'], part['forecast'], part['released'], part['paid'], part['pending'], label])
    return [Dataset('Vendas do parceiro', sale_headers, rows, notes),
            Dataset('Parcelas do parceiro',
                    ['Parceiro', 'Data da venda', 'Venda', 'Cliente', 'Parcela', 'Vencimento', 'Valor da parcela',
                     'Recebido do cliente', 'Situação', 'Comissão da parcela', 'Liberada', 'Paga', 'Comissão a receber', 'Situação da venda'],
                    parts, notes),
            Dataset('Fechamento do parceiro', ['Parceiro', *(label for _, label in TOTAL_COLUMNS),
                    'Comissão liberada a receber'], totals, notes)]


def pdf_sections(person, width):
    from reportlab.platypus import KeepTogether
    from apps.reporting.pdf_layout import p, table, SECTION, SMALL, HEADER, HEADER_NUMBER, NUMBER, BOLD_NUMBER, fmt

    show_costs = person['show_partner_costs']
    columns = [('Data / venda', 1.45), ('Cliente / produtos', 3.5), ('Valor da venda', 1.15)]
    if show_costs:
        columns += [('Custos', 1.05), ('Impostos', 1.05)]
    columns += [('Lucro / base da comissão' if show_costs else 'Base da comissão', 1.35), ('Recebidas', .95), ('Comissão total', 1.2)]
    result = []
    for group_label, sales in person['receipt_groups']:
        data = [[p(label, HEADER if i < 2 else HEADER_NUMBER) for i, (label, _) in enumerate(columns)]]
        for sale in sales:
            reference = f"{sale['date']:%d/%m/%Y}\n{sale['reference']}"
            values = [p(reference), [p(sale['customer'] or 'Cliente não informado'), p(sale['products'], SMALL)],
                      p(sale['value'], NUMBER)]
            if show_costs:
                values += [p(sale['costs'], NUMBER), p(sale['tax'], NUMBER)]
            base = [p(sale['base'], NUMBER)]
            if show_costs and sale['profit'] != sale['base']:
                base.append(p(f"Lucro {fmt(sale['profit'])}", SMALL))
            values += [base, p(sale['receipt_progress'], NUMBER), p(sale['forecast'], BOLD_NUMBER)]
            data.append(values)
        result += [p(f'Vendas {group_label.lower()}', SECTION),
                   table(data, [width * w / sum(v for _, v in columns) for _, w in columns])]
        headers = ['Venda / parcela', 'Vencimento', 'Valor da parcela', 'Recebido do cliente',
                   'Comissão da parcela', 'Comissão liberada', 'Comissão paga', 'Comissão a receber']
        data = [[p(label, HEADER if i < 2 else HEADER_NUMBER) for i, label in enumerate(headers)]]
        for sale in sales:
            for part in sale['parts']:
                data.append([p(f"{sale['reference']} · {part['number']}/{sale['count']}"), p(part['due']),
                             *(p(part[key], NUMBER) for key in ('amount', 'received', 'forecast', 'released', 'paid', 'pending'))])
        result += [p(f'Parcelas · {group_label}', SECTION),
                   table(data, [width*w for w in (.19, .11, .115, .12, .12, .115, .11, .12)])]
    if not result:
        result.append(p('Nenhuma venda ou saldo em aberto neste período.'))
    metrics = [*person['closing'], ('Comissão liberada a receber', person['total'])]
    result.append(KeepTogether([
        p('Fechamento do período', SECTION),
        table([[p(label, HEADER_NUMBER) for label, _ in metrics],
               [p(f'R$ {fmt(value)}', BOLD_NUMBER) for _, value in metrics]],
              [width / len(metrics)] * len(metrics)),
        p(NOTES, SMALL),
    ]))
    return result
