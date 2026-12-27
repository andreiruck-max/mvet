"""Read-only projections shared by the printable statement and its workbook."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re

from django.utils import timezone
from apps.reporting.datasets import Dataset
from apps.reporting.files import xlsx
from .services import ZERO

MODES = {'payment': 'Demonstrativo para pagamento', 'full': 'Demonstrativo completo',
         'audit': 'Memória de cálculo e auditoria'}


@dataclass
class Section:
    title: str
    headers: list
    rows: list
    widths: list
    note: str = ''


def rate(value):
    return None if value is None else f'{value:.4f}%'.replace('.', ',')


def adjustments(person, start):
    # Collapse each contract first. Separate rules or different rate paths must
    # never inherit the first/last rate of another sale in the same month.
    chains = {}
    for plan, row in zip(person['change_plans'], person['changes'], strict=True):
        if row[4] < start:
            continue
        reason = row[5] or 'Revisão'
        rule = re.search(r'regra (\d+), revisão \d+', reason)
        before, after = row[11:13] if person['show_partner_costs'] else (None, None)
        if rule:
            reason = 'Imposto · regra ' + rule[1]
        elif (before is not None or after is not None) and 'imposto' not in reason.lower():
            reason = 'Imposto · ' + reason
        key = plan, row[3], reason
        chain = chains.setdefault(key, [before, after, ZERO])
        if after is not None:
            chain[1] = after
        chain[2] += row[9]
    groups = defaultdict(Decimal)
    for (_, period, reason), (before, after, impact) in chains.items():
        groups[period, reason, rate(before), rate(after)] += impact
    return [list(key) + [v] for key, v in groups.items() if v]


def offsets(person, start, sales):
    used = defaultdict(Decimal)
    detail = []
    for key, _, lines in person['blocks']:
        if key != 'offset':
            continue
        for credit, day, amount, debt in lines:
            if day < start:
                continue
            used[debt.plan_id] += amount
            detail.append([day, debt.plan.sale.reference, debt.number,
                           credit.plan.sale.reference, credit.number, amount])
    rows = []
    for plan, sale in sales.items():
        residual = max(ZERO, -sale['pending'])
        if used.get(plan) or (residual and sale['paid']):
            rows.append([sale['invoice'], sale['customer'], sale['paid'], sale['released'],
                         used[plan] + residual, used[plan], residual])
    return rows, detail


def receipts(sales, events, start, details, costs):
    lots = defaultdict(list)
    for e in events:
        if e.date >= start:
            lots[e.installment_id].append(e)
    lines = []
    for sale in sales.values():
        for part in sale['parts']:
            if not part['month_received']:
                continue
            entries = lots[part['id']]
            # Keep partial receipts on their actual dates. Attribute subsequent
            # revaluations once, at the installment level, never per receipt.
            days = defaultdict(lambda: [ZERO, ZERO, ZERO])
            for e in entries:
                if e.received:
                    days[e.date][0] += e.received
                    days[e.date][1] += e.released
                    days[e.date][2] += e.net
            for e in entries:
                if not e.received:
                    days[max(days)][1] += e.released
                    days[max(days)][2] += e.net
            for day, amounts in days.items():
                lines.append((day, sale, f"{part['number']}/{sale['count']}", amounts))
    lines.sort(key=lambda line: line[0])
    if not details:
        grouped = {}
        for day, sale, _, amounts in lines:
            total = grouped.setdefault(sale['plan_id'], [day, sale, '', [ZERO]*3])
            total[0] = day
            total[3] = [a+b for a,b in zip(total[3], amounts)]
        lines = sorted(grouped.values(), key=lambda line: line[0])
    headers = ['NF','Cliente','Venda','Receb.' if details else 'Último receb.']
    widths = [44,150,54,54]
    if details:
        headers += ['Parc.']
        widths += [33]
    headers += ['Venda total']
    widths += [61]
    if costs:
        headers += ['Custos NF','Impostos NF','Lucro / base']
        widths += [61,55,59]
    headers += ['Recebido no mês','Comissão revista','Líquido da linha']
    widths += [62,59,57]
    rows = []
    seen = set()
    totals = [ZERO]*3
    for day, sale, part, amounts in lines:
        economic = [sale['value']]
        if costs:
            economic += [sale['costs'],sale['tax'],sale['profit'] if sale['basis']=='PROFIT' else sale['base']]
        if sale['plan_id'] in seen:
            economic = [None]*len(economic)
        seen.add(sale['plan_id'])
        rows.append([sale['invoice'],sale['customer'],sale['date'],day] +
                    ([part] if details else []) + economic + amounts)
        totals = [a+b for a,b in zip(totals, amounts)]
    rows.append(['Total'] + [None]*(len(headers)-4) + totals)
    return Section('Recebimentos do período', headers, rows, widths,
                   'Valores econômicos aparecem uma vez por venda. Revisões da parcela entram no último recebimento. '
                   'O líquido das linhas considera baixas e compensações. O fechamento inclui também saldos de outras parcelas.')


def future(sales, cutoff, details):
    groups = defaultdict(lambda: [ZERO, ZERO])
    rows = []
    summaries = []
    for s in sales.values():
        before = len(rows)
        for p in s['parts']:
            if p['remaining'] <= ZERO:
                continue
            day = p['due']
            state = ('Vencida' if day < cutoff else 'No mês' if day.replace(day=1) == cutoff.replace(day=1)
                     else 'A vencer')
            amounts = [p['remaining'], max(ZERO, p['forecast']-p['released'])]
            key = day.replace(day=1), state
            groups[key] = [a+b for a,b in zip(groups[key], amounts)]
            rows.append([s['invoice'],s['customer'],s['date'],f"{p['number']}/{s['count']}",
                         day,state,*amounts])
        if not details and len(rows)>before:
            summaries.append([s['invoice'],s['customer'],s['date'],len(rows)-before,
                              min(r[4] for r in rows[before:]),sum(r[-2] for r in rows[before:]),
                              sum(r[-1] for r in rows[before:])])
    if rows:
        yield Section('Previsão mensal', ['Vencimento','Situação','Saldo do cliente','Comissão futura'],
                      [[day.strftime('%m/%Y'),state,*groups[day,state]]
                       for day,state in sorted(groups)], [1,1,1,1],
                      'Estimativas condicionadas ao recebimento. Não integram o valor a pagar.')
        if details:
            yield Section('Parcelas em aberto', ['NF','Cliente','Venda','Parc.','Vencimento','Situação',
                          'Saldo do cliente','Comissão futura'], sorted(rows,key=lambda r:r[4]), [1,4,1,1,1,1,1.5,1.5])

        else:
            yield Section('Vendas em aberto', ['NF','Cliente','Venda','Parcelas','Próx. vencimento',
                          'Saldo do cliente','Comissão futura'], sorted(summaries,key=lambda r:r[4]), [1,4,1,1,1.5,1.5,1.5])


def project(person, events, start, end, mode, *, parts=True, products=False, history=False):
    today = timezone.localdate()
    payee = person['payee']
    sales = {s['plan_id']:s for s in person['partner_sales']}
    costs = person['show_partner_costs']
    title = MODES[mode]
    status = 'Parcial' if today <= end else 'Encerrado'
    identity = f'{payee} · {payee.get_kind_display()} · {start:%d/%m/%Y} a {end:%d/%m/%Y} · {status} · Emissão {today:%d/%m/%Y}'
    revised = adjustments(person, start)
    paid, detail = offsets(person, start, sales)
    sections = [
        Section('Composição do pagamento', ['Descrição','Valor'], person['settlement'], [3,1],
                'Pagamentos reduzem o saldo. Compensações já incluídas no líquido, sem novo desconto.'),
        Section('Ajustes consolidados', ['Origem','Motivo','Inicial','Final','Impacto'], revised,
                [15,31,19,19,16], 'Impacto líquido na comissão liberada, por competência original.'),
        Section('Indicadores comerciais', ['Indicador','Valor'],person['closing'][:4],[3,1]),
    ]
    if paid:
        sections.append(Section('Compensações de pagamentos', ['NF','Cliente','Pago','Definitiva liberada',
                                'A compensar no mês','Compensado','Residual'],paid,[1,3,1,1.5,1.5,1.3,1],
                                'Valores já incluídos no fechamento. Saldo residual após compensações.'))
    received = receipts(sales, events, start, parts, costs)
    if len(received.rows)>1:
        totals = received.rows[-1]
        settlement = dict(person['settlement'])
        remainder = settlement['Saldo líquido a pagar'] - settlement['Saldo devedor a transportar'] - totals[-1]
        bridge = [['Comissão revisada dos recebimentos', totals[-2]],
                  ['Baixas e compensações nas linhas', totals[-1] - totals[-2]],
                  ['Saldo líquido de outras parcelas', remainder]]
        sections.append(Section('Conferência do líquido', ['Componente','Valor'], bridge, [3,1],
                                'Conferência informativa. Os valores já integram o fechamento acima.'))
        sections.append(received)
    if mode in ('full','audit'):
        sections.extend(future(sales, min(today,end), parts))
    if history or mode=='audit':
        if person['changes']:
            changes = [r[:11]+[rate(r[11]),rate(r[12])]+r[13:] if costs else r for r in person['changes']]
            sections.append(Section('Revisões individuais', person['change_headers'],changes,
                                    [1,2,1,1,1,3]+[1]*(len(person['change_headers'])-6)))
        if detail:
            sections.append(Section('Compensações individuais', ['Data','NF de origem','Parcela','NF do crédito',
                                    'Parcela','Valor'],detail,[1,2,1,2,1,1]))
    if products or mode=='audit':
        items = [[s['invoice'],s['customer'],line] for s in sales.values()
                 if mode!='payment' or s['month_received'] for line in s['products'].splitlines()]
        if items:
            sections.append(Section('Produtos vendidos',['NF','Cliente','Quantidade e produto'],items,[1,3,6]))
    if mode=='audit':
        sections.extend(audit_sections(person,events,start,end,costs))
    return title, identity, sections


def workbook(reports, company, *, brand='#1B1C4A'):
    sheets = []
    for i, (title, identity, sections) in enumerate(reports, 1):
        prefix = f'{i} ' if len(reports)>1 else ''
        for s in sections:
            sheets.append(Dataset(prefix+s.title,s.headers,s.rows,f'{identity} · {title} · {s.note}'))
    sheets[0].sections = sheets[1:]
    return xlsx(sheets[0],company,brand=brand)


def audit_sections(person, events, start, end, costs):
    from apps.sales.models import SaleCostRevision, SaleTaxRevision
    from apps.core.models import AuditLog
    from .models import CommissionPlan
    # A manual revision before the first receipt may have no ledger entry.
    manual = AuditLog.objects.filter(entity=CommissionPlan._meta.label, operation='commission_adjust',
                                    after__payee_id=person['payee'].pk, occurred_at__date__range=(start,end))
    if manual:
        yield Section('Alterações manuais',['Data','ID da venda','Taxa anterior','Nova taxa','Antes','Depois','Motivo'],
                      [[timezone.localdate(log.occurred_at),log.after.get('sale_id'),log.before.get('rate'),
                        log.after.get('rate'),Decimal(log.before['total']),Decimal(log.after['total']),
                        log.after.get('reason')] for log in manual],[2,2,2,2,2,2,6])
    kinds = {'RECEIVE':'Recebimento','REVERSE_RECEIPT':'Estorno de recebimento','ADJUST':'Revisão manual',
             'SALE_STATE':'Situação da venda','SALE_VALUES':'Revisão da venda','SCHEDULE':'Cronograma'}
    ledger = []
    payments = []
    for e in events:
        part = e.installment
        ref = part.plan.sale.reference
        if e.date >= start:
            ledger.append([e.pk,e.date,ref,part.number,kinds.get(e.command.kind,e.command.kind),e.command.reason,
                           e.received,e.released,e.paid,e.net,e.reversal_of_id])
        for allocation in e.allocations.all():
            payment = allocation.payment
            if start <= payment.date <= end:
                payments.append([payment.pk,payment.date,payment.period,payment.method,ref,part.number,
                                 allocation.amount,payment.reversal_of_id,payment.command.reason])
    if ledger:
        yield Section('Livro do período',['ID','Data','Venda','Parc.','Evento','Motivo','Cliente pagou',
                      'Liberado','Pago até corte','Saldo','Estorna'],ledger,[1,1.5,2,1,2,4,1.5,1.5,1.5,1.5,1])
    if payments:
        yield Section('Pagamentos e estornos',['ID','Data','Apuração','Método','Venda','Parc.','Valor','Estorna',
                      'Motivo'],sorted(payments,key=lambda p:p[1]),[1,2,2,2,2,1,2,1,5])
    if costs:
        scope = dict(company_id=1,sale__company_id=1,sale__commission_plan__payee=person['payee'],sale__date__lte=end)
        changes = SaleCostRevision.objects.filter(**scope,created_at__date__range=(start,end)).select_related('sale')
        if changes:
            yield Section('Revisões de custo',['Data','Venda','Ajuste anterior','Novo ajuste','Motivo'],
                          [[timezone.localdate(c.created_at),c.sale.reference,c.before_adjustment,c.after_adjustment,
                            c.reason] for c in changes],[1,2,2,2,5])
        taxes = SaleTaxRevision.objects.filter(**scope,change__created_at__date__range=(start,end)).select_related(
            'sale','change').order_by('change_id','pk')
        if taxes:
            yield Section('Revisões tributárias',['Data','Venda','Regra','Anterior','Nova','Imposto anterior',
                          'Imposto final','Motivo'],[[timezone.localdate(c.change.created_at),c.sale.reference,
                          c.change.rule_id,c.before_snapshot.get('rate'),c.after_snapshot.get('rate'),
                          c.before_amount,c.after_amount,c.change.reason] for c in taxes],[2,2,1,2,2,2,2,5])
