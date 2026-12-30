"""Agro statements use the monthly snapshot, never Mercadovet allocations."""
from collections import defaultdict
from datetime import date
from decimal import Decimal as D

from django.db.models import Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.utils import timezone

from apps.core.models import Company
from apps.core.services import audit
from apps.finance.models import FinancialOperation
from apps.sales.models import SaleCorrection, SaleItem, SaleTaxRevision
from .exports import issuer
from .models import AgroPayment, AgroPlan
from .statement_pdf import render
from .statements import Section, MODES, workbook, rate


def forecast(partner, end, detailed):
    from .agro import effective_terms, release
    from .agro_closing import as_of
    contracts = []
    as_of(partner,end,contracts=contracts)
    monthly = defaultdict(lambda: [D(0),D(0)])
    parts = []
    for sale, rule, received in contracts:
        face = sale.products_amount - sale.discount + sale.shipping_received
        if sale.status != 'CONFIRMED' or face <= received:
            continue
        dates = effective_terms(sale, rule.terms)
        cumulative = D(0)
        for n,(due,amount) in enumerate(dates,1):
            start = max(cumulative,received)
            cumulative = min(face,cumulative+amount)
            if cumulative <= start:
                continue
            value = (release(sale, cumulative, rule.basis, terms=rule.terms)
                     - release(sale, start, rule.basis, terms=rule.terms))
            bucket = due.replace(day=1)
            monthly[bucket][0] += cumulative-start
            monthly[bucket][1] += value
            parts.append([sale.reference,n,due,cumulative-start,value])
    yield Section('Previsão mensal',['Mês contratual','Saldo','Comissão prevista'],
        [[m.strftime('%m/%Y'),*monthly[m]] for m in sorted(monthly)],[2,1,1],
        'Prazos do plano de comissão da venda. A previsão não libera pagamento e não altera a agenda financeira.')
    if detailed:
        yield Section('Parcelas em aberto',['Venda','Parcela','Vencimento contratual','Saldo','Comissão prevista'],
                      parts,[3,1,2,1,1])


def project(partner, month, summary, saved, mode, options, *, show_tax=False):
    end = date.fromisoformat(summary['end'])
    position = D(summary['balance'])
    finance = Section('Composição do pagamento',['Descrição','Valor'],[
        ['Saldo anterior',D(summary['opening'])], ['Liberações e acréscimos',D(summary['positive'])],
        ['Reduções',D(summary['negative'])], ['Pagamentos líquidos',-D(summary['paid'])],
        ['Valor líquido a pagar',max(position,D(0))], ['Saldo devedor a transportar',max(-position,D(0))]], [3,1])
    scope = dict(company_id=2, sale__company_id=2, sale__agro_plan__rule__partner=partner)
    changes = SaleCorrection.objects.filter(**scope, created_at__date__range=(month,end)).select_related('sale').order_by('pk')
    # Fold each sale separately before grouping equal rate paths by month.
    rates = {}
    if show_tax:
        revisions = SaleTaxRevision.objects.filter(**scope, change__company_id=2,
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
    sections = [finance,adjustments,Section('Movimento Agro',['Indicador','Valor'],[
        ['Liberações e acréscimos',D(summary['positive'])],['Principal líquido no mês',sum((r[1] for r in rows),D(0))]],
        [3,1]), Section('Variação por venda',['Venda','Principal no mês','Anterior','Acumulado','Variação'],rows,[3,1,1,1,1])]
    if 'parts' in options or mode=='audit':
        receipts = FinancialOperation.objects.filter(company_id=2,title__company_id=2,
            title__sale__company_id=2,title__sale__agro_plan__rule__partner=partner,kind='SETTLEMENT',
            status='POSTED',date__lte=end,created_at__date__lte=end).filter(
                Q(date__gte=month)|Q(created_at__date__gte=month)|Q(reversal__date__gte=month)|
                Q(reversal__created_at__date__gte=month)).select_related('title__sale','reversal').order_by('date','pk')
        detail = []
        for op in receipts:
            start = max(op.date,timezone.localdate(op.created_at))
            undo = getattr(op,'reversal',None)
            stop = max(undo.date,timezone.localdate(undo.created_at),start) if undo else None
            if month <= start <= end:
                detail.append([start,op.title.sale.reference,op.receipt_number or 'Única',op.principal])
            if stop and month <= stop <= end:
                detail.append([stop,op.title.sale.reference,op.receipt_number or 'Única',-op.principal])
        sections.append(Section('Recebimentos do período',['Reconhecimento','Venda','Parcela','Principal'],detail,[1,3,1,1]))
    if mode in ('full','audit'):
        sections.extend(forecast(partner,end,'parts' in options or mode=='audit'))
        payments = AgroPayment.objects.filter(partner=partner,created_at__date__range=(month,end)).order_by('pk')
        if mode == 'audit':
            payments = payments.select_related('title_operation__reversal_of')
        sections.append(Section('Pagamentos e estornos',['Data','Operação','Valor'],
            [[timezone.localdate(p.created_at),p.pk,p.amount] for p in payments],[1,2,1]))
    if 'products' in options or mode=='audit':
        items = SaleItem.objects.filter(**scope,sale_id__in=[r['sale'] for r in lines]).select_related('sale').order_by('pk')
        sections.append(Section('Produtos vendidos',['Venda','SKU','Produto','Quantidade'],
            [[i.sale.reference,i.sku_snapshot,i.name_snapshot,str(i.quantity)] for i in items],[2,1,5,1]))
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
                Q(sale__confirmed_at__date__gte=month) | Q(sale_id__in=[r['sale'] for r in lines])
            ).select_related('sale', 'rule').order_by('sale__date', 'pk')
        rules = []
        for plan in plans:
            rule = plan.rule
            condition = ('Valor fixo' if rule.fixed_total is not None else
                         f'{rate(rule.percent)} · {rule.get_basis_display()}')
            rules.append([plan.sale.reference, rule.get_source_display(), condition, plan.original])
        sections.append(Section('Condições na confirmação', ['Venda', 'Origem', 'Cálculo', 'Comissão inicial'],
            rules, [2, 2, 4, 2], 'Vendas confirmadas ou com movimento no período. Valores iniciais, antes de revisões.'))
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
    if 'history' in options or mode=='audit':
        sections.append(Section('Revisões da Agro',['Data','Venda','Motivo','Variação contratual'],history,[1,2,2,1]))
    status = 'Fechado' if saved else 'Prévia'
    return MODES[mode], f'{partner} · MVet Agro · {month:%d/%m/%Y} a {end:%d/%m/%Y} · {status}', sections


def download(request, partner, month, summary, saved):
    fmt = request.GET['export']
    mode = request.GET.get('report_type','payment')
    if fmt not in ('xlsx','pdf') or mode not in MODES:
        return HttpResponseBadRequest('Confira formato e demonstrativo.')
    company = Company.objects.get(pk=2)
    from apps.accounts.company_access import has_company_permission
    show_tax = all(has_company_permission(request.user,2,code) for code in ('core.view_costs','core.view_margins'))
    report = project(partner,month,summary,saved,mode,request.GET,show_tax=show_tax)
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
