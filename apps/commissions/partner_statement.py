"""Monthly partner statement. Forecasts describe the current contract; cash entitlements use the reporting cutoff."""
from decimal import Decimal

from django.db.models import Exists, F, OuterRef, Q, Sum
from django.utils.formats import number_format

from apps.reporting.datasets import Dataset
from .models import CommissionPlan, Installment
from .services import rounded
from .closing import HEADERS, TAX_HEADERS, LABELS

ZERO = Decimal('0.00')
NOTES = ('Vendido e comissão total usam as vendas ativas do mês. Recebido soma os recebimentos '
         'líquidos registrados no mês, inclusive de vendas anteriores. A receber dos clientes é o '
         'saldo das parcelas em aberto no fechamento. A comissão liberada no período soma as liberações '
         'e os estornos pela data efetiva, inclusive de vendas de meses anteriores. '
         'A diferença liberada considera apenas a parte recebida. Valor negativo reduz o crédito ou gera débito. '
         'Valor positivo complementa a comissão. Compensações mostram a absorção '
         'de saldo devedor pelos créditos e já estão incluídas no saldo líquido.')
TOTAL_COLUMNS = (
    ('sold', 'Total vendido no período'),
    ('received', 'Recebido no período'),
    ('outstanding', 'A receber dos clientes'),
    ('commission', 'Comissão total das vendas do período'),
    ('earned', 'Comissão liberada no período'),
)


def statements(people, events, start, end, *, show_costs, statement_export=False, offset_plans=()):
    """people is the authorized monthly payee queryset, including the selected payee filter."""
    partners = people if statement_export else people.filter(kind='PARTNER_PROFIT')
    movement_plans = set(offset_plans)
    balances = {}
    reversed_receipts = {event.reversal_of_id for event in events if event.reversal_of_id}
    last_receipt = {}
    for event in events:
        installment = event.installment
        if not statement_export and installment.plan.payee.kind != 'PARTNER_PROFIT':
            continue
        balance = balances.setdefault(installment.pk, dict(received=ZERO, month_received=ZERO, month_released=ZERO, released=ZERO, paid=ZERO, pending=ZERO))
        if event.received > 0 and event.pk not in reversed_receipts:
            last_receipt[installment.pk] = event.date
        balance['received'] += event.received
        if event.date >= start:
            balance['month_received'] += event.received
            balance['month_released'] += event.released
        balance['released'] += event.released
        balance['paid'] += event.paid
        balance['pending'] += event.pending
        if event.date >= start or event.pending or any(
                start <= a.payment.date <= end for a in event.allocations.all()):
            movement_plans.add(installment.plan_id)

    open_parts = Installment.objects.filter(plan_id=OuterRef('pk')).annotate(
        received_to_cutoff=Sum('entries__received', filter=Q(entries__date__lte=end), default=ZERO)
    ).filter(received_to_cutoff__lt=F('amount'))
    plans = CommissionPlan.objects.filter(company_id=1,sale__company_id=1,payee__in=partners, sale__date__lte=end).filter(
        Q(sale__date__gte=start) | Q(pk__in=movement_plans) | (Q(cancelled=False) & Exists(open_parts))).select_related(
        'sale','payee').prefetch_related('sale__items','installments').order_by('sale__date', 'sale_id')
    result = {}
    for plan in plans:
        sale = plan.sale
        parts = []
        full_count = partial_count = 0
        for item in plan.installments.all():
            balance = balances.get(item.pk, dict(received=ZERO, month_received=ZERO, month_released=ZERO, released=ZERO, paid=ZERO, pending=ZERO))
            received = balance['received']
            full_count += int(received >= item.amount)
            partial_count += int(0 < received < item.amount)
            state = 'Recebida' if received >= item.amount else 'Parcial' if received else 'Em aberto'
            parts.append(dict(id=item.pk, number=item.number, due=item.due_date, amount=item.amount,
                received_on=last_receipt.get(item.pk),
                state=state, remaining=ZERO if plan.cancelled else item.amount - received,
                forecast=ZERO if plan.cancelled else item.forecast,
                **balance))

        row = dict(in_period=sale.date >= start, plan_id=plan.pk, invoice=sale.invoice_number or sale.reference, reference=sale.reference, date=sale.date, customer=plan.customer or sale.customer_name,
            products='\n'.join(f'{number_format(item.quantity.normalize())} × {item.name_snapshot}'
                               for item in sale.items.all()), value=plan.sale_value,
            basis=plan.basis, base=plan.base, rate=plan.rate, manual=plan.override_total is not None,
            cancelled=plan.cancelled, forecast=ZERO if plan.cancelled else plan.total,
            count=len(parts), full=full_count, partial=partial_count, parts=parts,
            month_received=sum((part['month_received'] for part in parts), ZERO),
            month_released=sum((part['month_released'] for part in parts), ZERO),
            outstanding=ZERO if plan.cancelled else sum((part['amount'] - part['received'] for part in parts), ZERO),
            released=sum((part['released'] for part in parts), ZERO),
            paid=sum((part['paid'] for part in parts), ZERO),
            pending=sum((part['pending'] for part in parts), ZERO))
        # Counts and closing balances use the entire contract. Detail lists only open
        # installments and those actually received in this reporting month.
        if not plan.cancelled and not statement_export:
            row['parts'] = [part for part in parts if part['remaining'] > 0 or
                            (part['received_on'] is not None and part['received_on'] >= start)]
        row['month_installments'] = ', '.join(
            f"{part['number']}/{len(parts)}" for part in parts if part['month_received'] > 0)
        row['receipt_progress'] = receipt_progress(row)
        if show_costs:
            row.update(costs=sale.effective_cmv + sale.shipping_paid + sale.fees + sale.other_costs + sale.extra_costs_total,
                       tax=sale.tax_amount + sale.difal, profit=rounded(sale.contribution + sale.commission))
        result.setdefault(plan.payee_id, []).append(row)
    return result


def receipt_groups(sales):
    # The selector already orders by sale date ascending, then by sale ID.
    groups = {label: [] for label in ('Recebidas', 'A receber', 'Canceladas')}
    for sale in sales:
        if sale['cancelled']:
            groups['Canceladas'].append(sale)
            continue
        if any(part['month_received'] > 0 for part in sale['parts']):
            groups['Recebidas'].append(sale)
        if sale['outstanding'] > 0:
            groups['A receber'].append(sale)
    return [(label, rows) for label, rows in groups.items() if rows]


def receipt_progress(sale):
    progress = f"{sale['full']} de {sale['count']}"
    if not sale['cancelled'] and sale['full'] < sale['count'] and (sale['full'] or sale['partial']):
        return f'{progress} · Parcial'
    return progress


def closing(sales):
    active_month = [sale for sale in sales if sale['in_period'] and not sale['cancelled']]
    totals = {
        'earned': sum((sale['month_released'] for sale in sales), ZERO),
        'sold': sum((sale['value'] for sale in active_month), ZERO),
        'received': sum((sale['month_received'] for sale in sales), ZERO),
        'outstanding': sum((sale['outstanding'] for sale in sales), ZERO),
        'commission': sum((sale['forecast'] for sale in active_month), ZERO),
    }
    return [(label, totals[key]) for key, label in TOTAL_COLUMNS]


REPORT_TYPES = (
    ('', 'Completo'),
    ('sales_received', 'Vendas recebidas'),
    ('parts_received', 'Parcelas recebidas'),
    ('sales_open', 'Vendas a receber'),
    ('parts_open', 'Parcelas a receber'),
)


def report_sections(person, report_type=''):
    """Classify each installment by its own net receipts, independently of sibling installments."""
    sales_by_group = dict(person['receipt_groups'])
    parts_by_group = {'Recebidas': [], 'A receber': [], 'Canceladas': []}
    for sale in person['partner_sales']:
        for part in sale['parts']:
            group = ('Canceladas' if sale['cancelled'] else
                     'Recebidas' if part['received'] >= part['amount'] else 'A receber')
            parts_by_group[group].append((sale, part))
    for group, suffix in [('Recebidas', 'received'), ('A receber', 'open'), ('Canceladas', 'cancelled')]:
        if not report_type or report_type == f'sales_{suffix}':
            yield 'sales', group, sales_by_group.get(group, [])
        if not report_type or report_type == f'parts_{suffix}':
            yield 'parts', group, parts_by_group[group]


def datasets(partners, start, end, report_type=''):
    notes = f'Apuração de {start:%d/%m/%Y} a {end:%d/%m/%Y}. {NOTES}'
    rows, parts, totals = [], [], []
    show_costs = any(person['show_partner_costs'] for person in partners)
    sale_headers = ['Parceiro', 'Data', 'Venda', 'Cliente', 'Produtos', 'Valor da venda']
    if show_costs:
        sale_headers += ['Custos', 'Impostos', 'Lucro antes da comissão']
    sale_headers += ['Base da comissão', 'Comissão total', 'Parcelas recebidas', 'Recebido no período',
                     'A receber dos clientes', 'Comissão a receber', 'Comissão liberada no período', 'Tipo de base', 'Parcelas com recebimento no mês', 'Situação da venda']
    for person in partners:
        name = str(person['payee'])
        totals.append([name, *(value for _, value in person['closing'] + person['settlement']), person['total']])
        for kind, label, entries in report_sections(person, report_type):
            if kind == 'parts':
                for sale, part in entries:
                    parts.append([name, sale['date'], sale['reference'], sale['customer'] or 'Cliente não informado', part['number'],
                                  part['due'], part['received_on'], part['amount'], part['received'], part['remaining'], part['state'],
                                  part['forecast'], part['released'], part['paid'], part['pending'], part['month_released'], label])
                continue
            for sale in entries:
                values = [name, sale['date'], sale['reference'], sale['customer'], sale['products'], sale['value']]
                if show_costs:
                    values.extend(sale.get(k) for k in ('costs', 'tax', 'profit'))
                rows.append([*values, sale['base'], sale['forecast'], sale['receipt_progress'],
                             sale['month_received'], sale['outstanding'], sale['pending'], sale['month_released'],
                             'Produtos − descontos' if sale['basis'] == 'PRODUCTS' else 'Lucro da venda', sale['month_installments'], label])
    changes = [[str(person['payee']), *row] for person in partners for row in person['changes']]
    extra = [Dataset('Ajustes de períodos anteriores',
                     ['Parceiro', *partners[0]['change_headers']], changes, notes)] if changes else []
    return [Dataset('Vendas do parceiro', sale_headers, rows, notes),
            Dataset('Parcelas do parceiro',
                    ['Parceiro', 'Data da venda', 'Venda', 'Cliente', 'Parcela', 'Vencimento', 'Último recebimento', 'Valor da parcela',
                     'Recebido do cliente', 'Saldo do cliente', 'Situação', 'Comissão da parcela', 'Liberada', 'Paga', 'Comissão a receber', 'Comissão liberada no período', 'Grupo da parcela'],
                    parts, notes),
            *extra, Dataset('Fechamento do parceiro', ['Parceiro', *(label for _, label in TOTAL_COLUMNS), *LABELS,
                    'Saldo líquido após compensações'], totals, notes)]


def pdf_sections(person, width, report_type=''):
    from reportlab.platypus import KeepTogether
    from apps.reporting.pdf_layout import p, table, SECTION, SMALL, HEADER, HEADER_NUMBER, NUMBER, BOLD_NUMBER, fmt

    show_costs = person['show_partner_costs']
    columns = [('Data / venda', 1.45), ('Cliente / produtos', 3.5), ('Valor da venda', 1.15)]
    if show_costs:
        columns += [('Custos', 1.05), ('Impostos', 1.05)]
    columns += [('Lucro / base da comissão' if show_costs else 'Base da comissão', 1.35), ('Recebidas', .95), ('Comissão total', 1.2)]
    result = []
    for kind, group_label, entries in report_sections(person, report_type):
        if not entries:
            continue
        if kind == 'parts':
            headers = ['Venda / cliente', 'Parcela / vencimento', 'Valor da parcela', 'Recebido do cliente',
                       'Saldo do cliente', 'Comissão da parcela', 'Liberada no mês', 'Paga', 'Comissão a receber']
            grid = [[p(label, HEADER if i < 2 else HEADER_NUMBER) for i, label in enumerate(headers)]]
            for sale, part in entries:
                identity = f"{sale['reference']} · {sale['date']:%d/%m/%Y}"
                dates = [p(f"{part['number']}/{sale['count']} · {fmt(part['due'])}")]
                if part['received_on']:
                    dates.append(p(f"Receb. {fmt(part['received_on'])}", SMALL))
                grid.append([[p(identity), p(sale['customer'] or 'Cliente não informado', SMALL)],
                             dates,
                             *(p(part[key], NUMBER) for key in
                               ('amount', 'received', 'remaining', 'forecast', 'month_released', 'paid', 'pending'))])
            result += [p(f'Parcelas {group_label.lower()}', SECTION),
                       table(grid, [width*w for w in (.225, .13, .09, .10, .095, .105, .08, .075, .10)])]
            continue
        data = [[p(label, HEADER if i < 2 else HEADER_NUMBER) for i, (label, _) in enumerate(columns)]]
        for sale in entries:
            reference = f"{sale['date']:%d/%m/%Y}\n{sale['reference']}"
            values = [p(reference), [p(sale['customer'] or 'Cliente não informado'), p(sale['products'], SMALL)],
                      p(sale['value'], NUMBER)]
            if show_costs:
                values += [p(sale['costs'], NUMBER), p(sale['tax'], NUMBER)]
            base = [p(sale['base'], NUMBER)]
            if sale['basis'] == 'PRODUCTS':
                base.append(p('Produtos − descontos', SMALL))
            elif show_costs and sale['profit'] != sale['base']:
                base.append(p(f"Lucro {fmt(sale['profit'])}", SMALL))
            values += [base, [p(sale['receipt_progress'], NUMBER), p(f"No mês: {sale['month_installments'] or '—'}", SMALL)],
                       [p(sale['forecast'], NUMBER), p(f"Liberada no mês: {fmt(sale['month_released'])}", SMALL),
                        p(f"Recebido no mês: {fmt(sale['month_received'])}", SMALL)]]
            data.append(values)
        result += [p(f'Vendas {group_label.lower()}', SECTION),
                   table(data, [width * w / sum(v for _, v in columns) for _, w in columns])]
    if not result:
        name = dict(REPORT_TYPES)[report_type] if report_type else 'Vendas e parcelas'
        result += [p(name, SECTION), p('Nenhum registro neste período.')]
    if person['adjustments']:
        result.append(p('Ajustes de períodos anteriores', SECTION))
        headers = person['change_headers']
        for row in person['changes']:
            lines = []
            for label, value in zip(headers, row):
                if value is None:
                    continue
                if isinstance(value, Decimal):
                    value = str(value).replace('.', ',') if '(%)' in label else 'R$ ' + fmt(value)
                elif hasattr(value, 'strftime'):
                    value = value.strftime('%d/%m/%Y')
                lines.append(f'{label}: {value}')
            result.append(p(' · '.join(lines), SMALL))
    metrics = [*person['closing'], ('Saldo líquido após compensações', person['total'])]
    result.append(KeepTogether([
        p('Fechamento do período', SECTION),
        table([[p(label, HEADER_NUMBER) for label, _ in metrics],
               [p(f'R$ {fmt(value)}', BOLD_NUMBER) for _, value in metrics]],
              [width / len(metrics)] * len(metrics)),
        *[table([[p(label, HEADER_NUMBER) for label, _ in group],
                 [p(f'R$ {fmt(value)}', BOLD_NUMBER) for _, value in group]],
                [width / len(group)] * len(group))
          for group in (person['settlement'][:5], person['settlement'][5:])],
        p(NOTES, SMALL),
    ]))
    return result


SALE_COLUMNS = (
    ('date', 'Data'), ('customer', 'Cliente'), ('value', 'Valor da venda'), ('costs', 'Custos'),
    ('tax', 'Impostos'), ('base', 'Lucro / base'), ('full', 'Recebidas'), ('forecast', 'Comissão total'),
)
PART_COLUMNS = (
    ('number', 'Parcela'), ('due', 'Vencimento'), ('amount', 'Valor'), ('received', 'Recebido do cliente'),
    ('forecast', 'Comissão da parcela'), ('month_released', 'Liberada no mês'), ('paid', 'Paga'), ('pending', 'Comissão a receber'),
)


def ordering(columns, requested):
    default = columns[0][0]
    descending = requested.startswith('-')
    key = requested.removeprefix('-')
    if key not in dict(columns):
        key, descending = default, False
    headers = []
    for field, label in columns:
        active = field == key
        headers.append(dict(label=label, next_order=f'-{field}' if active and not descending else field,
                            direction=('descending' if descending else 'ascending') if active else 'none'))
    return key, descending, headers


def order_screen(person, sale_order, part_order):
    columns = SALE_COLUMNS
    if not person['show_partner_costs']:
        columns = [(key, 'Base da comissão' if key == 'base' else label)
                   for key, label in columns if key not in ('tax', 'costs')]
    sale_key, sale_desc, person['sale_headers'] = ordering(columns, sale_order)
    part_key, part_desc, person['part_headers'] = ordering(PART_COLUMNS, part_order)

    def sale_value(sale):
        if sale_key == 'customer':
            return (sale['customer'] or '').casefold()
        if sale_key == 'full':
            return sale['full'], sale['partial'], sale['count']
        return sale[sale_key]

    for _, sales in person['receipt_groups']:
        sales.sort(key=sale_value, reverse=sale_desc)
        for sale in sales:
            sale['parts'].sort(key=lambda part: part[part_key], reverse=part_desc)
