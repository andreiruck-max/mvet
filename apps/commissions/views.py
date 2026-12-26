from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.shortcuts import get_object_or_404,redirect,render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from apps.sales.models import Sale
from . import forms,services as s,selectors as q
from .models import CommissionPlan,CommissionSettings,Payee,Entry,Payment,Installment

def error(form,exc):form.add_error(None,exc if isinstance(exc,ValidationError) else 'Registro duplicado ou alterado. Reabra a página.')

@login_required
@require_http_methods(['GET'])
def index(request,review=False):
    form=forms.FilterForm(request.GET,actor=request.user)
    s.access(request.user)
    rows=q.filtered(request.user,form.cleaned_data) if form.is_valid() else []
    people=q.payees(request.user);month=timezone.localdate().replace(day=1)
    events=Entry.objects.filter(installment__plan__payee__in=people)
    paid=Payment.objects.filter(payee__in=people)
    balances=[s.balance(p) for p in people]
    cards={'released':s.total(events.filter(date__gte=month),'released'),'paid':s.total(paid.filter(date__gte=month),'amount'),
        'pending':sum((max(s.ZERO,b) for b in balances),s.ZERO),'compensation':-sum((min(s.ZERO,b) for b in balances),s.ZERO),'received':events.filter(date__gte=month,received__gt=0).values('installment').distinct().count(),
        'people':sum(b>0 for b in balances)}
    return render(request,'commissions/index.html',{'form':form,'page':Paginator(rows,50).get_page(request.GET.get('page')),'cards':cards,'review':review},status=200 if form.is_valid() else 400)

@login_required
@require_http_methods(['GET'])
def detail(request,pk):
    plan=q.decorate(get_object_or_404(q.plans(request.user),pk=pk))
    events=Entry.objects.filter(installment__plan=plan).select_related('installment','command__actor','reversal').order_by('-date','-pk')
    from apps.core.models import AuditLog
    history=AuditLog.objects.filter(entity='commissions.CommissionPlan',entity_id=str(plan.pk)).select_related('actor')
    from django.utils.formats import number_format
    labels={'basis':'Tipo de base','base':'Base de comissão','rate':'Percentual','total':'Comissão prevista','override_total':'Total manual','cancelled':'Cancelada'}
    operations={'commission_create':'Definição da comissão','commission_adjust':'Ajuste da comissão','commission_sale_values':'Correção dos valores da venda','commission_sale_state':'Cancelamento / recuperação','commission_receipt':'Recebimento registrado','commission_receipt_reversal':'Recebimento estornado','commission_schedule':'Revisão do cronograma'}
    for log in history:
        log.description=operations.get(log.operation,'Atualização da comissão')
        log.changes=[]
        for name,label in labels.items():
            old=log.before.get(name);new=log.after.get(name)
            if old==new:continue
            def display(value):
                if value is None:return '—'
                if isinstance(value,bool):return 'Sim' if value else 'Não'
                if name=='basis':return dict(CommissionPlan._meta.get_field('basis').choices).get(value,value)
                from decimal import Decimal
                return number_format(Decimal(value),4 if name=='rate' else 2,force_grouping=True)
            log.changes.append((label,display(old),display(new)))
        old_rows={r['id']:r for r in log.before.get('schedule',[])}
        for n,row in enumerate(log.after.get('schedule',[]),1):
            old=old_rows.get(row['id'],{})
            if row!=old:
                log.changes.append((f'Parcela {n}',f"R$ {old.get('amount','—')} · {old.get('due_date','—')}",f"R$ {row['amount']} · {row['due_date']}"))
    return render(request,'commissions/detail.html',{'plan':plan,'events':events,'history':history})

@login_required
@require_http_methods(['GET','POST'])
def create(request,sale_id=None):
    s.manage(request.user)
    if sale_id:
        previous=CommissionPlan.objects.filter(sale_id=sale_id).first()
        if previous:return redirect('commission_detail',pk=previous.pk)
    initial={'sale':sale_id,'reason':'Comissão definida para a venda.'}
    if sale_id:
        sale=get_object_or_404(Sale,company_id=1,pk=sale_id)
        imported=getattr(sale,'bling_import',None)
        initial['customer']=sale.customer_name or (imported.source.get('customer_name','') if imported else '')
        if sale.commission_installments:
            from datetime import date
            initial['schedule']='\n'.join(f"{date.fromisoformat(row['due_date']):%d/%m/%Y};{row['amount']}" for row in sale.commission_installments)
    form=forms.PlanForm(request.POST if request.method=='POST' else None,initial=initial)
    if request.method=='POST' and form.is_valid():
        d=form.cleaned_data
        try:plan=s.create_plan(actor=request.user,sale_id=d['sale'].pk,payee_id=d['payee'].pk,customer=d['customer'],rate=d['rate'],override_total=d['override_total'],installments=d['installments'],key=d['key'],reason=d['reason'])
        except (ValidationError,IntegrityError) as exc:error(form,exc)
        else:messages.success(request,'Comissão prevista criada; o custo da venda foi atualizado.');return redirect('commission_detail',pk=plan.pk)
    defaults=CommissionSettings.objects.filter(pk=1).first()
    return render(request,'commissions/form.html',{'form':form,'title':'Definir comissão da venda','help':'Frete fica fora da base. O total substitui a comissão da venda na DRE. As parcelas controlam apenas a liberação, sem gerar contas a receber ou movimento bancário.','defaults':defaults,'payees':Payee.objects.filter(active=True)})

@login_required
@require_http_methods(['GET','POST'])
def action(request,pk,kind):
    s.manage(request.user);plan=None
    if kind=='receive':
        item=get_object_or_404(Installment.objects.select_related('plan'),pk=pk);plan=item.plan
        form=forms.ReceiptForm(request.POST if request.method=='POST' else None,initial={'amount':item.amount-s.total(item.entries,'received')})
        title=f'Registrar recebimento · parcela {item.number}';help='Registro para liberar comissão. Não gera entrada bancária nem conta a receber.'
    elif kind=='adjust':
        plan=get_object_or_404(CommissionPlan,pk=pk)
        form=forms.AdjustForm(request.POST if request.method=='POST' else None,initial={'revision':plan.revision,'rate':plan.rate,'override_total':plan.override_total})
        title='Ajustar comissão';help='Ajusta o custo da venda e registra a diferença liberada hoje. Pagamentos anteriores permanecem preservados.'
    elif kind=='reverse_receipt':
        event=get_object_or_404(Entry.objects.select_related('installment__plan'),pk=pk);plan=event.installment.plan
        form=forms.ReverseForm(request.POST if request.method=='POST' else None);title='Estornar recebimento';help='Comissão já paga pode gerar saldo negativo a compensar.'
    elif kind=='reverse_payment':
        get_object_or_404(Payment,pk=pk)
        form=forms.ReverseForm(request.POST if request.method=='POST' else None);title='Estornar pagamento de comissão';help='Registra a devolução / correção efetiva e reabre o saldo, preservando o pagamento original.'
    else:
        from django.http import Http404
        raise Http404
    if request.method=='POST' and form.is_valid():
        try:
            kwargs={'actor':request.user,**form.cleaned_data}
            if kind=='receive':s.receive(installment_id=pk,**kwargs)
            elif kind=='adjust':s.adjust(plan_id=pk,**kwargs)
            elif kind=='reverse_receipt':s.reverse_receipt(entry_id=pk,**kwargs)
            else:s.reverse_payment(payment_id=pk,**kwargs)
        except (ValidationError,IntegrityError) as exc:error(form,exc)
        else:
            messages.success(request,'Operação registrada com histórico.')
            return redirect('commission_detail',pk=plan.pk) if plan else redirect('commission_payments')
    return render(request,'commissions/form.html',{'form':form,'title':title,'help':help,'plan':plan})

@login_required
@require_http_methods(['GET','POST'])
def schedule(request,pk):
    s.manage(request.user);plan=get_object_or_404(CommissionPlan,pk=pk)
    data=request.POST if request.method=='POST' else None
    form=forms.ScheduleActionForm(data,initial={'revision':plan.revision})
    rows=forms.ScheduleRows(data,initial=[{'installment_id':i.pk,'due_date':i.due_date,'amount':i.amount} for i in plan.installments.all()])
    if request.method=='POST' and form.is_valid() and rows.is_valid():
        try:s.revise_schedule(actor=request.user,plan_id=pk,rows=rows.cleaned_data,**form.cleaned_data)
        except (ValidationError,IntegrityError) as exc:error(form,exc)
        else:messages.success(request,'Cronograma revisado, com histórico e ajuste da liberação.');return redirect('commission_detail',pk=pk)
    return render(request,'commissions/schedule.html',{'plan':plan,'form':form,'rows':rows})

@login_required
@require_http_methods(['GET','POST'])
def payment(request):
    s.manage(request.user);form=forms.PaymentForm(request.POST if request.method=='POST' else None)
    if request.method=='POST' and form.is_valid():
        d=dict(form.cleaned_data);payee=d.pop('payee')
        try:s.pay(actor=request.user,payee_id=payee.pk,**d)
        except (ValidationError,IntegrityError) as exc:error(form,exc)
        else:messages.success(request,'Pagamento registrado e alocado às liberações mais antigas do período.');return redirect('commission_payments')
    return render(request,'commissions/form.html',{'form':form,'title':'Registrar pagamento de comissão','help':'Registre somente pagamento efetivamente realizado. A alocação é automática, das liberações mais antigas até o mês escolhido, descontando compensações. Não gera outro débito bancário ou despesa na DRE.'})

@login_required
@require_http_methods(['GET'])
def payments(request):
    rows=Payment.objects.filter(payee__in=q.payees(request.user)).select_related('payee','command__actor','reversal').prefetch_related('allocations__entry__installment__plan__sale')
    return render(request,'commissions/payments.html',{'page':Paginator(rows,50).get_page(request.GET.get('page'))})

@login_required
@require_http_methods(['GET'])
def monthly(request):
    s.access(request.user)
    form=forms.MonthForm(dict({'month':timezone.localdate().strftime('%Y-%m')}, **request.GET.dict()),actor=request.user)
    rows=[];events=[];start=end=None
    if form.is_valid():
        if 'export' in request.GET:
            from .exports import export_monthly
            from django.http import HttpResponseBadRequest
            try:
                return export_monthly(request, form.cleaned_data['month'], form.cleaned_data.get('payee'),
                                      report_type=form.cleaned_data['report_type'], status=form.cleaned_data['status'],
                                      options={k: form.cleaned_data[k] for k in ('products','parts','history')})
            except ValidationError as exc:
                return HttpResponseBadRequest('; '.join(exc.messages))
        rows,events,start,end=q.monthly(request.user,form.cleaned_data['month'],form.cleaned_data.get('payee'),form.cleaned_data['status'])
    from .partner_statement import NOTES, order_screen
    for row in rows:
        if 'partner_sales' in row:
            if request.user.is_superuser:
                from .obligations import outstanding
                row['linked_titles'] = list(outstanding(row['payee']))
            order_screen(row, request.GET.get('sale_order', 'date'), request.GET.get('part_order', 'number'))
            row['screen_groups'] = row['receipt_groups']
            if row['status'] == 'pending':
                row['screen_groups'] = [(label, [sale for sale in sales
                                         if sale['pending'] or sale['outstanding'] and not sale['cancelled']])
                                        for label, sales in row['receipt_groups']]
                row['screen_groups'] = [group for group in row['screen_groups'] if group[1]]
    return render(request, 'commissions/monthly.html', {
        'form': form, 'rows': rows, 'events': events,
        'start': start, 'end': end, 'partner_notes': NOTES, 'expanded_plan': request.GET.get('plan'),
    }, status=200 if form.is_valid() else 400)

@login_required
@require_http_methods(['GET','POST'])
def settings(request,pk=None):
    s.manage(request.user);obj=get_object_or_404(Payee,pk=pk) if pk else None
    form=forms.PayeeForm(request.POST if request.method=='POST' and request.POST.get('action')=='payee' else None,instance=obj)
    config=CommissionSettings.objects.filter(pk=1).first()
    default=forms.DefaultForm(request.POST if request.method=='POST' and request.POST.get('action')=='default' else None,initial={'rate':config.default_rate if config else 0})
    if request.method=='POST':
        current=default if request.POST.get('action')=='default' else form
        if current.is_valid():
            try:
                if current is default:s.configure_default(actor=request.user,**default.cleaned_data)
                else:s.configure(actor=request.user,data=form.cleaned_data,pk=pk)
            except (ValidationError,IntegrityError) as exc:error(current,exc)
            else:messages.success(request,'Configuração salva. Percentuais de vendas anteriores foram preservados.');return redirect('commission_settings')
    from django.db.models import Prefetch
    from apps.sales.models import SalesChannel
    channels = SalesChannel.objects.filter(active=True, company_id=1).order_by('name')
    people = Payee.objects.select_related('user').prefetch_related(
        Prefetch('sales_channels', queryset=channels, to_attr='active_channels'))
    return render(request,'commissions/settings.html',{'form':form,'default_form':default,
                  'payees':people,'editing':obj,'global_rate':config.default_rate if config else None})


@login_required
@require_http_methods(['GET', 'POST'])
def link_title(request, pk):
    from apps.accounts.access import master
    from .obligations import bind
    master(request.user)
    payee = get_object_or_404(q.payees(request.user), pk=pk, kind='PARTNER_PROFIT')
    form = forms.TitleLinkForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        title_id, revision = map(int, form.cleaned_data['title'].split(':'))
        try:
            bind(actor=request.user, payee_id=pk, title_id=title_id, revision=revision,
                 reason=form.cleaned_data['reason'])
        except (ValidationError, IntegrityError) as exc:
            error(form, exc)
        else:
            messages.success(request, 'Título conciliado. Registre a baixa pelo Financeiro.')
            return redirect('commission_monthly')
    target = max(s.ZERO, s.balance(payee))
    return render(request, 'commissions/form.html', {
        'form': form, 'title': f'Vincular título de {payee}',
        'help': f'O saldo pendente será atualizado para o saldo líquido atual de R$ {target:.2f}. '
                'Escolha apenas o título consolidado de Comissões já apropriadas deste parceiro. '
                'Saldo zero encerra a obrigação. Baixas anteriores precisam estar registradas na apuração.',
    })


@login_required
@require_http_methods(['POST'])
def check_history(request):
    from .review import check_history as check
    from apps.accounts.access import master
    master(request.user)
    person = get_object_or_404(q.payees(request.user), pk=request.POST['payee']) if request.POST.get('payee') else None
    count, findings, fixed = check(request.user, person)
    return render(request, 'commissions/check.html', {'count': count, 'findings': findings, 'fixed': fixed, 'automatic': count - len(fixed)})
