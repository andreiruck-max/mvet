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
from apps.sales.models import SaleCorrection, SaleItem
from .exports import issuer
from .models import AgroPayment
from .statement_pdf import render
from .statements import Section, MODES, workbook


def forecast(partner, end, detailed):
    from .agro import release
    from .agro_closing import as_of
    contracts = []
    as_of(partner,end,contracts=contracts)
    monthly = defaultdict(lambda: [D(0),D(0)])
    parts = []
    for sale, rule, received in contracts:
        face = sale.products_amount - sale.discount + sale.shipping_received
        if sale.status != 'CONFIRMED' or face <= received:
            continue
        dates = sorted((date.fromisoformat(p['due_date']),D(p['amount']))
                       for p in sale.commission_installments) or [(sale.date,face)]
        cumulative = D(0)
        for n,(due,amount) in enumerate(dates,1):
            start = max(cumulative,received)
            cumulative = min(face,cumulative+amount)
            if cumulative <= start:
                continue
            value = release(sale,cumulative,rule.basis)-release(sale,start,rule.basis)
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


def project(partner, month, summary, saved, mode, options):
    end = date.fromisoformat(summary['end'])
    position = D(summary['balance'])
    finance = Section('Composição do pagamento',['Descrição','Valor'],[
        ['Saldo anterior',D(summary['opening'])], ['Liberações e acréscimos',D(summary['positive'])],
        ['Reduções',D(summary['negative'])], ['Pagamentos líquidos',-D(summary['paid'])],
        ['Valor líquido a pagar',max(position,D(0))], ['Saldo devedor a transportar',max(-position,D(0))]], [3,1])
    scope = dict(company_id=2, sale__company_id=2, sale__agro_plan__rule__partner=partner)
    changes = SaleCorrection.objects.filter(**scope, created_at__date__range=(month,end)).select_related('sale').order_by('pk')
    totals = defaultdict(D)
    history = []
    for change in changes:
        delta = D(change.after['commission']) - D(change.before['commission'])
        if delta:
            trigger = {'TAX':'Imposto','COST':'Custo'}.get(change.after.get('commission_trigger'),'Revisão')
            totals[change.sale.date.strftime('%m/%Y'),trigger] += delta
            history.append([timezone.localdate(change.created_at),change.sale.reference,trigger,delta])
    adjustments = Section('Ajustes consolidados',['Origem','Motivo','Variação contratual'],
        [[origin,reason,value] for (origin,reason),value in totals.items() if value],[1,1,1],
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
        sections.append(Section('Pagamentos e estornos',['Data','Operação','Valor'],
            [[timezone.localdate(p.created_at),p.pk,p.amount] for p in payments],[1,2,1]))
    if 'products' in options or mode=='audit':
        items = SaleItem.objects.filter(**scope,sale_id__in=[r['sale'] for r in lines]).select_related('sale').order_by('pk')
        sections.append(Section('Produtos vendidos',['Venda','SKU','Produto','Quantidade'],
            [[i.sale.reference,i.sku_snapshot,i.name_snapshot,str(i.quantity)] for i in items],[2,1,5,1]))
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
    report = project(partner,month,summary,saved,mode,request.GET)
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
