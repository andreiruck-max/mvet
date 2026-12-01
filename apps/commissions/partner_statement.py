"""Monthly partner statement. Forecasts describe the current contract; cash entitlements use the reporting cutoff."""
from decimal import Decimal

from django.db.models import Q
from django.utils.formats import number_format

from apps.reporting.datasets import Dataset
from .models import CommissionPlan

ZERO = Decimal('0.00')
NOTES = ('Venda, custos e comissão prevista usam as condições vigentes na emissão. '
         'Recebimentos, liberações e pagamentos consideram a data efetiva até o fechamento do mês. '
         'Inclui vendas do mês e vendas anteriores com movimento no mês ou comissão pendente. '
         'A receber = comissão liberada menos pagamentos ao parceiro. Valor negativo é saldo a compensar.')


def statements(people, events, start, end, *, show_costs):
    """people is the authorized monthly payee queryset, including the selected payee filter."""
    partners = people.filter(kind='PARTNER_PROFIT')
    movement_plans = set()
    balances = {}
    for event in events:
        installment = event.installment
        if installment.plan.payee.kind != 'PARTNER_PROFIT':
            continue
        balance = balances.setdefault(installment.pk, dict(received=ZERO, released=ZERO, paid=ZERO))
        balance['received'] += event.received
        balance['released'] += event.released
        balance['paid'] += event.paid
        if event.date >= start or event.pending or any(
                start <= a.payment.date <= end for a in event.allocations.all()):
            movement_plans.add(installment.plan_id)

    plans = CommissionPlan.objects.filter(payee__in=partners, basis='PROFIT', sale__date__lte=end).filter(
        Q(sale__date__gte=start) | Q(pk__in=movement_plans)).select_related(
        'sale','payee').prefetch_related('sale__items','installments').order_by('sale__date','sale_id')
    result = {}
    for plan in plans:
        sale = plan.sale
        parts = []
        full_count = partial_count = 0
        for item in plan.installments.all():
            balance = balances.get(item.pk, dict(received=ZERO, released=ZERO, paid=ZERO))
            received = balance['received']
            full_count += int(received >= item.amount)
            partial_count += int(0 < received < item.amount)
            state = 'Recebida' if received >= item.amount else 'Parcial' if received else 'Em aberto'
            parts.append(dict(number=item.number, due=item.due_date, amount=item.amount,
                state=state, forecast=ZERO if plan.cancelled else item.forecast,
                pending=balance['released']-balance['paid'], **balance))

        row = dict(reference=sale.reference, date=sale.date, customer=plan.customer or sale.customer_name,
            products='\n'.join(f'{number_format(item.quantity.normalize())} × {item.name_snapshot}'
                               for item in sale.items.all()), value=plan.sale_value,
            base=plan.base, rate=plan.rate, manual=plan.override_total is not None,
            cancelled=plan.cancelled, forecast=ZERO if plan.cancelled else plan.total,
            count=len(parts), full=full_count, partial=partial_count, parts=parts,
            released=sum((part['released'] for part in parts), ZERO),
            paid=sum((part['paid'] for part in parts), ZERO),
            pending=sum((part['pending'] for part in parts), ZERO))
        if show_costs:
            row.update(cmv=sale.effective_cmv, tax=sale.tax_amount+sale.difal,
                other=sale.shipping_paid+sale.fees+sale.other_costs+sale.extra_costs_total,
                adjustment=sale.revenue_adjustment, profit=sale.contribution+sale.commission)
        result.setdefault(plan.payee_id, []).append(row)
    return result


def datasets(partners):
    """Sales appear once. Installments have their own references and amounts."""
    rows, parts = [], []
    show_costs = any(person.get('show_partner_costs') for person in partners)
    sale_headers = ['Parceiro','Data','Venda','Cliente','Produtos','Valor da venda']
    if show_costs:
        sale_headers += ['CMV','Impostos (incl. DIFAL)','Frete pago, taxas e outros custos',
                         'Ajuste de receita','Lucro antes da comissão']
    sale_headers += ['Base da comissão','Percentual (%)','Cálculo','Comissão prevista',
                     'Qtd. parcelas','Recebidas integralmente','Parciais','Comissão liberada','Já paga','A receber']
    for person in partners:
        for sale in person.get('partner_sales', []):
            identity = [str(person['payee']),sale['date'],sale['reference'],sale['customer']]
            values = [*identity,sale['products'],sale['value']]
            if show_costs:
                values.extend(sale.get(k) for k in ('cmv','tax','other','adjustment','profit'))
            method = 'Cancelada' if sale['cancelled'] else 'Valor manual' if sale['manual'] else 'Percentual'
            rows.append([*values,sale['base'],sale['rate'],method,sale['forecast'],sale['count'],
                         sale['full'],sale['partial'],sale['released'],sale['paid'],sale['pending']])
            for part in sale['parts']:
                parts.append([*identity,part['number'],part['due'],part['amount'],part['received'],part['state'],
                              part['forecast'],part['released'],part['paid'],part['pending']])
    return [Dataset('Vendas do parceiro',sale_headers,rows,NOTES), Dataset('Parcelas do parceiro',
        ['Parceiro','Data da venda','Venda','Cliente','Parcela','Vencimento','Valor da parcela',
         'Recebido do cliente','Situação do recebimento','Comissão da parcela','Liberada','Já paga','A receber'],
        parts,NOTES)]


def pdf_sections(person, width):
    from apps.reporting.pdf_layout import p, table, SECTION, SMALL, HEADER, NUMBER, fmt
    result = [p('Parceiro comercial · demonstrativo por venda', SECTION), p(NOTES, SMALL)]
    for sale in person['partner_sales']:
        result.append(p(f"{sale['date']:%d/%m/%Y} · {sale['reference']} · {sale['customer']}", SECTION))
        result.append(p(sale['products']))
        cols = [('Valor da venda','value')]
        if person['show_partner_costs']:
            cols += [('CMV','cmv'),('Impostos incl. DIFAL','tax'),('Frete pago, taxas e outros','other'),
                     ('Ajuste de receita','adjustment'),('Lucro antes da comissão','profit')]
        cols.append(('Base da comissão','base'))
        result.append(table([[p(label,HEADER) for label,_ in cols],
                             [p(sale[key],NUMBER) for _,key in cols]], [width/len(cols)]*len(cols)))
        method = 'Cancelada' if sale['cancelled'] else 'Valor manual' if sale['manual'] else f"{number_format(sale['rate'], 4)}%"
        result.append(p(f"{method} · Comissão prevista R$ {fmt(sale['forecast'])} · "
                        f"Parcelas recebidas {sale['full']}/{sale['count']} · Parciais {sale['partial']} · "
                        f"A receber R$ {fmt(sale['pending'])}", SMALL))
        cols = [('Parcela','number'),('Vencimento','due'),('Valor da parcela','amount'),
                ('Recebido do cliente','received'),('Comissão da parcela','forecast'),('Liberada','released'),
                ('Já paga','paid'),('A receber','pending')]
        result.append(table([[p(label,HEADER) for label,_ in cols]] +
            [[p(part[key],NUMBER) for _,key in cols] for part in sale['parts']], [width/len(cols)]*len(cols)))
    if not person['partner_sales']:
        result.append(p('Nenhuma venda ou comissão pendente neste período.', SMALL))
    return result
