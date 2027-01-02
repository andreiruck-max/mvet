"""Agro statements use the monthly snapshot, never Mercadovet allocations."""
from collections import defaultdict
from datetime import date
from decimal import Decimal as D

from django.db.models import Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.utils import timezone

from apps.core.models import Company
from apps.core.services import audit
from .agro_commercial import commercial, forecast, receipts
from .closing import LABELS
from apps.sales.models import SaleCorrection, SaleItem, SaleTaxRevision
from .exports import issuer
from .models import AgroPayment, AgroPlan
from .statement_pdf import render
from .statements import Section, MODES, workbook, rate


def enabled(options, name):
    return str(options.get(name, '')).lower() in ('1', 'true', 'on', 'yes')


def project(partner, month, summary, saved, mode, options, *, show_tax=False, show_customers=False):
    end = date.fromisoformat(summary['end'])
    position = D(summary['balance'])
    sales, indicators = commercial(partner, month, end)
    if not show_customers:
        for row in sales.values():
            row['customer'] = ''
    detailed = enabled(options, 'parts')
    received = receipts(sales, detailed, show_tax)
    revised = received.rows[-1][-1] if received.rows else D(0)
    opening, paid = D(summary['opening']), D(summary['paid'])
    movement = D(summary['positive']) + D(summary['negative'])
    # Keep credits and debits from different sales separate. The saved ledger is authoritative.
    differences = {line['sale']: D(line['difference']) for line in summary['lines']}
    for pk, sale in sales.items():
        differences[pk] = differences.get(pk, D(0)) - sale['month_released']
    positive = sum((v for v in differences.values() if v > 0), D(0))
    negative = sum((v for v in differences.values() if v < 0), D(0))
    absorbed = min(max(-opening, D(0)), max(movement, D(0)))
    values = (max(opening, D(0)), max(-opening, D(0)), revised, positive, negative,
              absorbed, paid, max(position, D(0)), max(-position, D(0)))
    finance = Section('Composição do pagamento', ['Descrição','Valor'], list(zip(LABELS, values)), [3,1],
        'Liberações líquidas de estornos nas condições do corte. A compensação do débito anterior '
        'já está incluída no saldo e não deve ser descontada novamente.')
    scope = Q(company_id=2, sale__company_id=2, sale__agro_plan__rule__partner=partner) & (
        Q(sale__agro_plan__assigned_at__isnull=True) | Q(sale__agro_plan__assigned_at__date__lte=end))
    changes = SaleCorrection.objects.filter(scope, created_at__date__range=(month,end)).select_related('sale').order_by('pk')
    # Fold each sale separately before grouping equal rate paths by month.
    rates = {}
    if show_tax:
        revisions = SaleTaxRevision.objects.filter(scope, change__company_id=2,
            change__created_at__date__range=(month,end)).order_by('change_id','pk')
        for revision in revisions:
            before, after = [rate(D(snapshot['rate'])) if snapshot.get('rate') is not None else None
                             for snapshot in (revision.before_snapshot,revision.after_snapshot)]
            key = revision.sale_id
            rates[key] = (rates.get(key,(before,None))[0],after)
    totals = defaultdict(D)
    history = []
    for change in changes:
        delta = D(change.after['commission']) - D(change.before['commission'])
        if delta:
            trigger = {'TAX':'Imposto','COST':'Custo','PLAN':'Condições'}.get(change.after.get('commission_trigger'),'Revisão')
            path = rates.get(change.sale_id, (None,None)) if trigger == 'Imposto' else (None,None)
            totals[change.sale.date.strftime('%m/%Y'),trigger,*path] += delta
            history.append([timezone.localdate(change.created_at),change.sale.reference,trigger,delta])
    adjustments = Section('Ajustes consolidados',['Origem','Motivo','Inicial','Final','Variação contratual'],
        [[*key,value] for key,value in totals.items() if value],[15,23,19,19,24],
        'Variação da comissão contratada. Só a parte liberada integra o saldo. Não somar novamente.')
    lines = summary['lines']
    rows = [[r['reference'],*[D(r[k]) for k in ('principal','previous','released','difference')]] for r in lines]
    sections = [finance, adjustments, indicators]
    if received.rows or movement or opening or paid:
        sections.append(Section('Conferência do líquido', ['Componente', 'Valor'], [
            ['Comissão revisada dos recebimentos', revised],
            ['Pagamentos líquidos', -paid],
            ['Saldo anterior e ajustes de outras parcelas', opening + movement - revised],
        ], [3, 1], 'Conferência informativa. Os valores já integram o fechamento acima.'))
    if received.rows:
        sections.append(received)
    if mode in ('full','audit'):
        sections.extend(forecast(partner, end, detailed, sales=sales))
        payments = AgroPayment.objects.filter(partner=partner,created_at__date__range=(month,end)).order_by('pk')
        if mode == 'audit':
            payments = payments.select_related('title_operation__reversal_of')
        if payments:
            sections.append(Section('Pagamentos e estornos',['Data','Operação','Valor'],
                [[timezone.localdate(p.created_at),p.pk,p.amount] for p in payments],[1,2,1]))
    if mode == 'audit' and rows:
        sections.append(Section('Variação por venda', ['Venda', 'Principal no mês', 'Anterior',
            'Acumulado', 'Variação'], rows, [3, 1, 1, 1, 1]))
    if enabled(options, 'products') or mode=='audit':
        selected = {r['sale'] for r in lines} | {pk for pk, row in sales.items()
            if row['days'] or (mode != 'payment' and (row['in_period'] or row['outstanding']))}
        items = SaleItem.objects.filter(scope,sale_id__in=selected).select_related('sale').order_by('pk')
        if items:
            sections.append(Section('Produtos vendidos',['Venda','Cliente','SKU','Produto','Quantidade'],
                [[i.sale.reference,sales[i.sale_id]['customer'],i.sku_snapshot,i.name_snapshot,str(i.quantity)]
                 for i in items],[2,3,1,5,1]))
    if mode == 'audit':
        linked = []
        for payment in payments:
            operation = payment.title_operation
            if operation:
                title_id = operation.title_id or operation.reversal_of.title_id
                linked.append([payment.pk, title_id, operation.pk, operation.date, payment.amount])
        if linked:
            sections.append(Section('Vínculos financeiros da Agro',
                ['Livro', 'Título', 'Operação', 'Data efetiva', 'Valor'], linked, [1, 1, 1, 2, 2],
                'Referências dos pagamentos e estornos já incluídos no fechamento.'))
        plans = AgroPlan.objects.filter(rule__partner=partner, sale__company_id=2,
            sale__confirmed_at__date__lte=end).filter(
                Q(assigned_at__isnull=True, sale__confirmed_at__date__gte=month)
                | Q(assigned_at__date__range=(month, end)) | Q(sale_id__in=[r['sale'] for r in lines])
            ).select_related('sale', 'rule').order_by('sale__date', 'pk')
        rules = []
        heading = 'Condições na confirmação'
        note = 'Vendas confirmadas ou com movimento no período. Valores iniciais, antes de revisões.'
        for plan in plans:
            rule = plan.rule
            condition = ('Valor fixo' if rule.fixed_total is not None else
                         f'{rate(rule.percent)} · {rule.get_basis_display()}')
            origin = rule.get_source_display()
            if plan.assigned_at:
                heading = 'Condições iniciais do plano'
                note = 'Planos registrados ou com movimento no período. Valores iniciais, antes de revisões.'
                origin += f' · {timezone.localdate(plan.assigned_at):%d/%m/%Y}'
            rules.append([plan.sale.reference, origin, condition, plan.original])
        sections.append(Section(heading, ['Venda', 'Origem', 'Cálculo', 'Comissão inicial'],
            rules, [2, 2, 4, 2], note))
        from .models import AgroPlanRevision
        changes = AgroPlanRevision.objects.filter(plan__rule__partner=partner, plan__sale__company_id=2,
            created_at__date__range=(month, end)).select_related('plan__sale').order_by('pk')
        revisions = []
        for change in changes:
            state = change.after
            if change.kind == 'SCHEDULE':
                condition = f"{len(state['terms'])} parcela(s)"
            elif state['fixed_total'] is not None:
                condition = f"Fixa · R$ {state['fixed_total'].replace('.', ',')}"
            else:
                condition = rate(D(state['percent']))
            revisions.append([timezone.localdate(change.created_at), change.plan.sale.reference,
                change.revision, condition, D(change.before['released']), D(state['released'])])
        if revisions:
            sections.append(Section('Revisões do plano', ['Data', 'Venda', 'Rev.', 'Condição', 'Liberado antes',
                'Liberado após'], revisions, [2, 3, 1, 3, 2, 2], 'Valores acumulados na data da revisão.'))
    if history and (enabled(options, 'history') or mode=='audit'):
        sections.append(Section('Revisões da Agro',['Data','Venda','Motivo','Variação contratual'],history,[1,2,2,1]))
    status = 'Fechado' if saved else 'Prévia'
    return MODES[mode], f'{partner} · MVet Agro · {month:%d/%m/%Y} a {end:%d/%m/%Y} · {status} · Emissão {timezone.localdate():%d/%m/%Y}', sections


def download(request, partner, month, summary, saved):
    fmt = request.GET['export']
    mode = request.GET.get('report_type','payment')
    if fmt not in ('xlsx','pdf') or mode not in MODES:
        return HttpResponseBadRequest('Confira formato e demonstrativo.')
    company = Company.objects.get(pk=2)
    from apps.accounts.company_access import has_company_permission
    show_tax = all(has_company_permission(request.user,2,code) for code in ('core.view_costs','core.view_margins'))
    report = project(partner, month, summary, saved, mode, request.GET, show_tax=show_tax,
                     show_customers=has_company_permission(request.user, 2, 'core.view_sales'))
    if sum(len(s.rows) for s in report[2]) > (2000 if fmt=='pdf' else 10000):
        return HttpResponseBadRequest('Limite de linhas excedido. Reduza os detalhes.')
    content = (workbook if fmt=='xlsx' else render)([report],issuer(company),brand='#14532D')
    audit(request.user,company,'export_report',after=dict(report='agro_commissions',mode=mode,
        partner=partner.pk,month=str(month),format=fmt))
    response = HttpResponse(content,content_type='application/pdf' if fmt=='pdf' else
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="agro-{partner.pk}-{month:%Y-%m}-{mode}.{fmt}"'
    response['Cache-Control'] = 'private, no-store'
    return response
