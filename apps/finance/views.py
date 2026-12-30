from decimal import Decimal
from datetime import timedelta
from collections import OrderedDict
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from apps.inventory.services import domain_lock
from django.db.models import F, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .models import FinancialAccount as Account, FinancialTitle as Title, FinancialOperation as Operation, FinancialEntry as Entry
from . import forms, services, selectors


def check_read(user):
    if not user.has_perm('core.operate_finance') and not user.has_perm('core.view_finance'): raise PermissionDenied


def error(form, exc):
    form.add_error(None,'; '.join(exc.messages) if isinstance(exc,ValidationError) else 'Registro duplicado ou inconsistente. Reabra e confira os dados.')


@login_required
@require_GET
def company_payables(request):
    from apps.accounts.company_access import has_company_permission
    from apps.core.models import Company

    scope = getattr(request, 'company_scope', None)
    if scope is None or scope.group or len(scope.company_ids) != 1:
        raise PermissionDenied
    company_id, = scope.company_ids
    if not has_company_permission(request.user, company_id, 'core.view_finance'):
        raise PermissionDenied
    paid = company_id == 2 and request.GET.get('status') == 'paid'
    rows = selectors.titles({'direction': 'PAY', 'status': 'paid' if paid else 'pending'}, company_id=company_id)
    total = None
    if company_id == 2:
        amount = 'settled' if paid else F('amount') - F('settled')
        total = rows.aggregate(value=Sum(amount, default=Decimal(0)))['value']
    return render(request, 'finance/company_payables.html', {
        'total': total,
        'company': Company.objects.get(pk=company_id), 'paid': paid,
        'page': Paginator(rows, 30).get_page(request.GET.get('page')),
    })


@login_required
def title_list(request):
    check_read(request.user)
    form=forms.FilterForm(request.GET or {'status':'pending'})
    rows=selectors.titles(form.cleaned_data) if form.is_valid() else Title.objects.none()
    return render(request,'finance/titles.html',{'form':form,'page':Paginator(rows,30).get_page(request.GET.get('page'))})


@login_required
@permission_required('core.operate_finance',raise_exception=True)
def title_new(request):
    initial={}
    if request.GET.get('account'):
        initial['account']=get_object_or_404(Account,company_id=1,pk=request.GET['account'],active=True)
    form=forms.TitleForm(request.POST or None,initial=initial)
    if request.method=='POST' and form.is_valid():
        data=dict(form.cleaned_data);key=data.pop('key')
        try:
            title=services.create_title(actor=request.user,key=key,data=data)
            messages.success(request,'Título registrado. Ainda não houve movimento bancário.')
            return redirect('financial_title',pk=title.pk)
        except (ValidationError,IntegrityError) as exc: error(form,exc)
    return render(request,'finance/form.html',{'form':form,'title':'Novo título / crédito ou débito previsto','button':'Registrar título','help':'Se a obrigação já existe, liquide o título original. Registre despesas operacionais em Despesas. Abra um título manual apenas para uma obrigação ainda sem registro.'})


@login_required
def title_detail(request,pk):
    check_read(request.user)
    title=get_object_or_404(Title.objects.select_related('account','sale','expense','purchase_installment__purchase'),company_id=1,pk=pk)
    settlement=forms.SettlementForm(initial={'principal':title.remaining,'actual':title.remaining,'account':title.account_id,'revision':title.revision})
    schedule=forms.ScheduleForm(initial={'due_date':title.due_date,'account':title.account_id,'notes':title.notes,'revision':title.revision})
    history=Paginator(title.edits.select_related('actor'),20).get_page(request.GET.get('page'))
    return render(request,'finance/title.html',{'history':history,'title':title,'settlement':settlement,'schedule':schedule,'operations':title.operations.select_related('reversal').order_by('-pk'),'reverse_form':forms.ReverseForm()})


@login_required
@permission_required('core.operate_finance',raise_exception=True)
@require_POST
def title_action(request,pk,action):
    title=get_object_or_404(Title,company_id=1,pk=pk)
    form={'settle':forms.SettlementForm,'schedule':forms.ScheduleForm,'cancel':forms.ReverseForm}[action](request.POST)
    if form.is_valid():
        data=dict(form.cleaned_data)
        try:
            if action=='settle':
                data['account_id']=data.pop('account').pk
                services.settle(actor=request.user,title_id=pk,**data)
            elif action=='schedule': services.schedule_title(actor=request.user,pk=pk,**data)
            else: services.cancel_title(actor=request.user,pk=pk,reason=data['reason'])
            messages.success(request,'Operação financeira confirmada.')
            return redirect('financial_title',pk=pk)
        except (ValidationError,IntegrityError) as exc: error(form,exc)
    return render(request,'finance/form.html',{'form':form,'title':title.description,'button':'Confirmar','help':'Confira os dados e tente novamente.'},status=400)


@login_required
@permission_required('core.view_finance',raise_exception=True)
def account_list(request):
    return render(request,'finance/accounts.html',{'page':Paginator(Account.objects.filter(company_id=1),30).get_page(request.GET.get('page'))})


@login_required
@permission_required(['core.operate_finance','core.view_finance'],raise_exception=True)
def account_edit(request,pk=None):
    account=get_object_or_404(Account,company_id=1,pk=pk) if pk else None
    form=forms.AccountForm(request.POST or None,instance=account,initial={} if pk else {'opening_date':timezone.localdate()})
    if request.method=='POST' and form.is_valid():
        try:
            saved=services.save_account(actor=request.user,data=form.cleaned_data,pk=pk)
            messages.success(request,'Conta salva.');return redirect('financial_account',pk=saved.pk)
        except (ValidationError,IntegrityError) as exc: error(form,exc)
    return render(request,'finance/form.html',{'form':form,'title':'Editar conta' if pk else 'Nova conta financeira','button':'Salvar conta','help':'Saldo inicial é o saldo no início do dia escolhido. Não inclua novamente as operações já contidas nele.'})


@login_required
@permission_required(['core.operate_finance','core.view_finance'],raise_exception=True)
@require_POST
def account_delete(request, pk, company_id=1):
    services.require_payment_context(request.user, company_id)
    if company_id == 2 and request.POST.getlist('company') != ['2']:
        return HttpResponse('Reabra a conta da Agro.', status=409)
    get_object_or_404(Account, company_id=company_id, pk=pk)
    try:
        services.delete_account(actor=request.user, pk=pk, company_id=company_id)
        messages.success(request,'Conta sem histórico excluída; operação registrada na auditoria.')
    except ValidationError as exc: messages.error(request,'; '.join(exc.messages))
    return redirect('agro_accounts' if company_id == 2 else 'financial_accounts')


@login_required
@permission_required('core.operate_finance',raise_exception=True)
def transfer_new(request):
    initial={}
    if request.GET.get('source'):
        initial['source']=get_object_or_404(Account,company_id=1,pk=request.GET['source'],active=True)
    form=forms.TransferForm(request.POST or None,initial=initial)
    if request.method=='POST' and form.is_valid():
        data=dict(form.cleaned_data);data['source_id']=data.pop('source').pk;data['destination_id']=data.pop('destination').pk
        try:
            op=services.transfer(actor=request.user,**data);return redirect('financial_operation',pk=op.pk)
        except (ValidationError,IntegrityError) as exc: error(form,exc)
    return render(request,'finance/form.html',{'form':form,'title':'Transferência entre contas','button':'Confirmar transferência','help':'A saída e a entrada são vinculadas. Não representam receita ou despesa. Data futura exige marcar Apenas prevista.'})


@login_required
def operation_detail(request, pk, company_id=1):
    services.require_payment_context(request.user, company_id)
    check_read(request.user)
    op=get_object_or_404(Operation.objects.select_related('title','reversal','reversal_of'),company_id=company_id,pk=pk)
    return render(request,'finance/operation.html',{'agro':company_id == 2,'operation':op,'entries':op.entries.select_related('account'),'form':forms.ReverseForm()})


@login_required
@permission_required('core.operate_finance',raise_exception=True)
@require_POST
def operation_action(request,pk,action):
    get_object_or_404(Operation,company_id=1,pk=pk)
    form=forms.ReverseForm(request.POST)
    if form.is_valid():
        try:
            if action=='post': services.post_transfer(actor=request.user,pk=pk,date=form.cleaned_data['date'])
            else: services.reverse(actor=request.user,pk=pk,**form.cleaned_data)
            messages.success(request,'Operação financeira confirmada.')
        except (ValidationError,IntegrityError) as exc: error(form,exc)
        else: return redirect('financial_operation',pk=pk)
    return render(request,'finance/form.html',{'form':form,'title':'Revisar operação financeira','button':'Confirmar'},status=400)


@login_required
@permission_required('core.view_finance',raise_exception=True)
@transaction.atomic
def cash(request):
    domain_lock()
    form=forms.CashForm(request.GET or {'period':'next15','mode':'actual'})
    rows=[];unallocated={};days=[];page=None;summary=None;today_summary=None;pending=[];matrix=[];day_totals=[]
    today=timezone.localdate()
    if form.is_valid():
        data=form.cleaned_data
        display=form.data.copy()
        display.update(start=data['start'].isoformat(),end=data['end'].isoformat(),mode=data['mode'])
        form.data=display
        account_id=data['account'].pk if data['account'] else None
        if data.get('category'):
            report = selectors.classified_cash_report(data)
            page = Paginator(report['rows'], 60).get_page(request.GET.get('page'))
            return render(request, 'finance/classified_cash.html', {'form': form, 'page': page, **report})
        rows,unallocated=selectors.daily_cash(data['start'],data['end'],account_id,active_only=True)
        summary=selectors.summarize_cash(rows,unallocated,data['end'],account_id)
        if data['start'] <= today <= data['end']:
            today_summary={'end':today,'actual':sum((row['final'] for row in rows if row['date']==today),Decimal('0'))}
        else:
            today_summary=selectors.cash_summary(today,today,account_id,active_only=True)
        pending=selectors.pending_cash_titles(data['end']).filter(direction='PAY').select_related('account','purchase_installment__purchase__supplier').order_by('due_date','pk')
        if account_id: pending=pending.filter(forecast_account_id=account_id)
        pending=Paginator(pending,20).get_page(request.GET.get('payments_page'))
        dates=[data['start']+timedelta(days=i) for i in range((data['end']-data['start']).days+1)]
        page=Paginator(dates,len(dates)).get_page(1)
        grouped=OrderedDict((date,[]) for date in page.object_list)
        for row in rows:grouped[row['date']].append(row)
        days=[{'date':date,'rows':values} for date,values in grouped.items()]
        matrix,day_totals=selectors.cash_matrix(rows,page.object_list,data['mode'])
        from apps.integrations.bank_services import balance_badge
        for bank in matrix:
            if bank['account'] is not None:
                bank['bling_badge'] = balance_badge(bank['account'])
    return render(request,'reporting/cash.html',{'form':form,'rows':rows,'days':days,'page':page,'unallocated':unallocated,'summary':summary,'pending':pending,'matrix':matrix,'day_totals':day_totals,'today':today,'today_summary':today_summary})


@login_required
@permission_required('core.view_finance',raise_exception=True)
@transaction.atomic
def cash_api(request):
    scope = getattr(request, 'company_scope', None)
    company_id = scope.company_ids[0] if scope else 1
    services.require_payment_context(request.user, company_id)
    domain_lock()
    form = _agro_cash_form(request) if company_id == 2 else forms.CashForm(request.GET)
    if not form.is_valid(): return JsonResponse({'errors':form.errors.get_json_data()},status=400)
    d=form.cleaned_data
    if d.get('category'):
        return JsonResponse({'classified_days': selectors.classified_cash_report(d, company_id=company_id)['rows']})
    rows, unallocated = selectors.daily_cash(d['start'], d['end'], d['account'].pk if d['account'] else None,
        active_only=True, company_id=company_id, include_forecast=company_id == 1 or d['mode'] == 'projected')
    return JsonResponse({'days':[{k:(getattr(v, 'pk', None) if k=='account' else str(v)) for k,v in row.items()} for row in rows if row['account'] or d['mode']=='projected'],'unallocated':{k:str(v) for k,v in unallocated.items()}})


@login_required
@permission_required('core.view_finance',raise_exception=True)
def day_detail(request, pk, date, company_id=1):
    from datetime import date as Date
    services.require_payment_context(request.user, company_id)
    account=get_object_or_404(Account,company_id=company_id,pk=pk)
    try: day=Date.fromisoformat(date)
    except ValueError:
        from django.http import Http404
        raise Http404
    rows=Entry.objects.filter(account=account,operation__date=day).select_related('operation').order_by('pk')
    pending = None
    mode = request.GET.get('mode')
    if company_id == 2 and mode != 'projected':
        mode = 'actual'
    if mode == 'actual':
        rows = rows.filter(operation__status='POSTED')
    elif mode == 'projected':
        today = timezone.localdate()
        forecast_day = max(today, account.opening_date)
        movements = Q(operation__status='POSTED', operation__date=day)
        if day == today:
            movements |= Q(operation__status='PLANNED', operation__date__lte=day)
        elif day > today:
            movements |= Q(operation__status='PLANNED', operation__date=day)
        rows = Entry.objects.filter(movements, account=account).select_related('operation').order_by('pk')
        if day >= forecast_day:
            titles = selectors.pending_cash_titles(day, company_id=company_id).filter(forecast_account_id=account.pk)
            if day > forecast_day:
                titles = titles.filter(due_date=day)
            titles = titles.select_related('purchase_installment__purchase__supplier')
            pending = Paginator(titles.order_by('due_date', 'pk'), 50).get_page(request.GET.get('titles_page'))
    rows = selectors.with_statement_details(rows)
    return render(request, 'finance/day.html', {'agro': company_id == 2, 'account':account, 'date':day, 'pending':pending,
        'page':Paginator(rows,50).get_page(request.GET.get('page'))})


@login_required
@permission_required('core.view_finance',raise_exception=True)
def account_detail(request,pk):
    from apps.reporting.forms import PeriodForm
    account=get_object_or_404(Account,company_id=1,pk=pk)
    data=request.GET.copy()
    if not any(data.get(key) for key in ('period','start','end')):
        data['period']='month'
    today=timezone.localdate()
    today_summary=selectors.cash_summary(today,today,account.pk)
    form=PeriodForm(data)
    form.fields.pop('channel')
    form.fields['category'] = forms.category_filter()
    rows=Entry.objects.none(); initial=None; summary=None; opening_in_period=False
    if form.is_valid():
        start,end=form.cleaned_data['start'],form.cleaned_data['end']
        opening_in_period=start<=account.opening_date<=end
        rows,initial=selectors.account_statement(account,start,end, category=form.cleaned_data['category'])
        if form.cleaned_data['category']:
            opening_in_period = False
        rows=selectors.with_statement_details(rows).order_by('-operation__date','-pk')
        summary=selectors.cash_summary(start,end,account.pk)
        summary['closing']=summary['projected'] if end>today else summary['actual']
        display=form.data.copy();display.update(start=start.isoformat(),end=end.isoformat());form.data=display
    pending=Title.objects.filter(account=account,status='OPEN',settled__lt=F('amount')).select_related('purchase_installment__purchase__supplier').order_by('due_date','pk')
    if form.is_valid() and form.cleaned_data['category']:
        pending = pending.filter(category=form.cleaned_data['category'], due_date__range=(start, end))
    from apps.integrations.bank_views import panel_context
    return render(request,'finance/account.html',{'account':account,'form':form,'initial':initial,'summary':summary,'today_summary':today_summary,'today':today,
        **panel_context(request,account,compact=True),
        'opening_in_period':opening_in_period,'page':Paginator(rows,50).get_page(request.GET.get('page')),'pending':Paginator(pending,20).get_page(request.GET.get('pending_page'))})


@login_required
@permission_required(['core.view_finance','core.operate_finance','core.create_financial_titles'],raise_exception=True)
def account_entry(request, pk, company_id=1):
    services.require_payment_context(request.user, company_id)
    if company_id == 2 and request.method == 'POST' and request.POST.getlist('company') != ['2']:
        return HttpResponse('Reabra a conta da Agro.', status=409)
    account=get_object_or_404(Account,company_id=company_id,pk=pk,active=True)
    direction=request.GET.get('direction')
    form=forms.AccountEntryForm(request.POST or None,initial={'direction':direction} if direction in ('PAY','RECEIVE') else {})
    if request.method=='POST' and form.is_valid():
        try:
            services.account_entry(actor=request.user,account_id=pk,company_id=company_id,**form.cleaned_data)
            messages.success(request,'Lançamento registrado na conta.')
            return redirect('agro_statement' if company_id == 2 else 'financial_account',pk=pk)
        except (ValidationError,IntegrityError) as exc:error(form,exc)
    return render(request,'finance/form.html',{'agro':company_id == 2,'form':form,'title':f'Lançar em {account.name}',
        'button':'Registrar lançamento','help':'Entrada ou saída já realizada. Para previsões, use Agendar entrada / saída na conta. Não repita compras, despesas ou títulos existentes: liquide o título original. Classificação de caixa não substitui o cadastro de despesa por competência. Transferências usam a opção própria.'})


@login_required
def title_edit(request,pk):
    from apps.accounts.access import master
    from .editing import edit_title
    master(request.user)
    title=get_object_or_404(Title.objects.select_related('expense'),company_id=1,pk=pk)
    if hasattr(title,'expense'):
        return redirect('expense_edit',pk=title.expense.pk)
    form=forms.TitleEditForm(request.POST if request.method=='POST' else None,instance=title)
    if request.method=='POST' and form.is_valid():
        data=dict(form.cleaned_data)
        revision=data.pop('revision');reason=data.pop('reason')
        try:
            edit_title(actor=request.user,pk=pk,revision=revision,reason=reason,data=data)
            messages.success(request,'Título atualizado. Histórico de pagamentos preservado.')
            return redirect('financial_title',pk=pk)
        except (ValidationError,IntegrityError) as exc:error(form,exc)
    return render(request,'finance/form.html',{'form':form,'title':'Editar título','button':'Salvar alterações',
        'help':'Altere os dados da obrigação e informe o motivo. O valor não pode ser menor que o principal liquidado. A conta prevista não transfere pagamentos anteriores. Em compras e vendas, a edição corrige somente a obrigação financeira; valores da nota, estoque e custos históricos permanecem no documento de origem. A classificação financeira não substitui a categoria de uma despesa na DRE.'},status=400 if request.method=='POST' else 200)


@login_required
@permission_required('core.operate_finance',raise_exception=True)
def settlement_form(request,pk):
    from django.urls import reverse
    from apps.core.services import require
    if request.method != 'GET':
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(['GET'])
    title=get_object_or_404(Title,company_id=1,pk=pk)
    require(request.user,'core.pay_titles' if title.direction=='PAY' else 'core.receive_titles')
    form=forms.SettlementForm(initial={'principal':title.remaining,'actual':title.remaining,'account':title.account_id,'revision':title.revision})
    return render(request,'finance/form.html',{
        'form':form,'title':'Pagar / antecipar parcela' if title.direction=='PAY' else 'Registrar recebimento',
        'button':'Confirmar liquidação','form_action':reverse('financial_settle',args=[pk]),
        'help':f'{title.description} · {title.counterparty_display} · Pendente R$ {title.remaining:.2f}. A baixa pode ser parcial. Confira conta, data e valor; baixas futuras também aparecem no realizado na data informada.',
    })


@login_required
@permission_required(['core.operate_finance','core.pay_titles'],raise_exception=True)
def due_payment(request,pk):
    from .models import DuePayment
    from .due_payments import confirm
    from django.utils.formats import number_format
    title = get_object_or_404(Title, company_id=1, pk=pk, direction='PAY')
    scheduled = DuePayment.objects.filter(title=title, enabled=True).first()
    form = forms.DuePaymentForm(request.POST if request.method == 'POST' else None,
        scheduled=bool(scheduled), initial={'account': scheduled.account_id if scheduled else title.account_id,
                                           'revision': title.revision})
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        cancel = data['action'] == 'cancel'
        try:
            confirm(actor=request.user, title_id=pk, account_id=data['account'].pk if data['account'] else None,
                    revision=data['revision'], cancel_schedule=cancel)
            messages.success(request, 'Programação desativada.' if cancel else
                             f'Pagamento registrado no realizado em {title.due_date:%d/%m/%Y}.')
            return redirect('financial_title', pk=pk)
        except (ValidationError, IntegrityError) as exc:
            error(form, exc)
    return render(request, 'finance/form.html', {'form': form, 'title': 'Pagar no vencimento',
        'button': 'Confirmar ação' if scheduled else 'Confirmar pagamento',
        'help': f'{title.description} · R$ {number_format(title.remaining, 2, force_grouping=True)} · '
                f'Vencimento {title.due_date:%d/%m/%Y}. A confirmação registra o saldo restante no fluxo '
                'realizado nessa data. O agendamento no banco é feito separadamente.'})


@login_required
@permission_required('core.view_finance',raise_exception=True)
def withdrawals(request, company_id=1):
    services.require_payment_context(request.user, company_id)
    form=forms.CashForm(request.GET or {'period':'month','mode':'actual'})
    form.fields.pop('mode')
    form.fields['account'].queryset = Account.objects.filter(company_id=company_id, active=True)
    form.fields.pop('category')
    result=None
    if form.is_valid():
        d=form.cleaned_data
        result=selectors.withdrawals(d['start'],d['end'],d['account'].pk if d['account'] else None, company_id=company_id)
    return render(request,'finance/withdrawals.html',{'form':form,'result':result,'agro':company_id==2})


@login_required
def title_reclassify(request, pk, company_id=1):
    services.require_payment_context(request.user, company_id)
    if company_id == 2 and request.method == 'POST' and request.POST.getlist('company') != ['2']:
        return HttpResponse('Reabra o título da Agro.', status=409)
    from apps.accounts.access import master
    from .editing import reclassify_title
    master(request.user)
    title = get_object_or_404(Title, company_id=company_id, pk=pk)
    form = forms.ReclassifyForm(request.POST if request.method == 'POST' else None,
                                initial={'revision': title.revision, 'category': title.category})
    if request.method == 'POST' and form.is_valid():
        try:
            reclassify_title(actor=request.user, pk=pk, company_id=company_id, **form.cleaned_data)
        except (ValidationError, IntegrityError) as exc:
            error(form, exc)
        else:
            messages.success(request, 'Classificação atualizada e registrada no histórico.')
            if company_id == 2:
                if title.sale_id:
                    return redirect('agro_receivable', pk=title.sale_id)
                return redirect('agro_payment', pk=pk)
            return redirect('financial_title', pk=pk)
    return render(request, 'finance/form.html', {'agro': company_id == 2, 'form': form, 'title': 'Reclassificar título',
        'button': 'Reclassificar', 'help': f'{title.description} · Atual: {title.get_category_display()}. '
        'A origem e as baixas são preservadas. Em títulos ligados a venda, compra ou despesa, '
        'a competência permanece no documento de origem.'},
        status=400 if request.method == 'POST' else 200)

@login_required
@require_http_methods(['GET', 'POST'])
def agro_accounts(request, pk=None):
    from apps.accounts.company_access import has_company_permission
    scope = getattr(request, 'company_scope', None)
    if not scope or scope.group or scope.company_ids != (2,) or not has_company_permission(request.user, 2, 'core.view_finance'):
        raise PermissionDenied
    accounts = Account.objects.filter(company_id=2)
    can_edit = all(has_company_permission(request.user, 2, perm) for perm in
                   ('core.manage_financial_accounts', 'core.operate_finance'))
    if request.method == 'POST' and 'company' in request.POST and request.POST.getlist('company') != ['2']:
        return HttpResponse('Reabra a conta da Agro.', status=409)
    if (request.method == 'POST' or pk is not None) and not can_edit:
        raise PermissionDenied
    account = get_object_or_404(accounts, pk=pk) if pk else Account(company_id=2)
    form = forms.AccountForm(request.POST if request.method == 'POST' else None, instance=account)
    if request.method == 'POST' and form.is_valid():
        try:
            services.save_account(actor=request.user, pk=pk, data=form.cleaned_data, company_id=2)
        except (ValidationError, IntegrityError) as exc:
            error(form, exc)
        else:
            messages.success(request, 'Conta da Agro salva.')
            return redirect('agro_accounts')
    return render(request, 'finance/agro_accounts.html', {'accounts':accounts, 'form':form, 'can_edit':can_edit})


def agro_payment_title(request, pk):
    services.require_payment_context(request.user, 2)
    return get_object_or_404(Title, Q(source='purchase_tax', purchase_tax_obligation__company_id=2,
        purchase_tax_obligation__purchase__company_id=2) | Q(source='manual') | Q(source='group_invoice') | Q(source='expense', expense__company_id=2) | Q(
        source='purchase', purchase_installment__purchase__status__in=('ORDERED', 'RECEIVED', 'CANCELLED'),
        purchase_installment__purchase__source__in=('bling', 'manual'), purchase_installment__company_id=2,
        purchase_installment__purchase__company_id=2), company_id=2, pk=pk)


@login_required
@permission_required(['core.operate_finance', 'core.schedule_financial_titles'], raise_exception=True)
@require_http_methods(['GET', 'POST'])
def agro_schedule(request, pk):
    title = agro_payment_title(request, pk)
    post = request.POST if request.method == 'POST' else None
    if post is not None and post.getlist('company') != ['2']:
        return HttpResponse('Reabra a previsão da Agro.', status=409)
    form = forms.ScheduleForm(post, initial=dict(revision=title.revision, due_date=title.due_date,
                                                 account=title.account_id, notes=title.notes))
    form.fields['account'].queryset = Account.objects.filter(company_id=2, active=True)
    if post is not None and form.is_valid():
        try:
            services.schedule_title(actor=request.user, pk=pk, company_id=2, **form.cleaned_data)
        except (IntegrityError, ValidationError) as exc:
            error(form, exc)
        else:
            messages.success(request, 'Previsão da Agro atualizada.')
            return redirect('agro_payment', pk=pk)
    return render(request, 'finance/form.html', dict(agro=True, form=form, title='Alterar previsão',
        button='Salvar previsão', help=f'{title.description} · Apenas o saldo em aberto entra na previsão.'))


@login_required
@require_http_methods(['GET', 'POST'])
def agro_payment(request, pk):
    title = agro_payment_title(request, pk)
    from apps.accounts.company_access import has_company_permission
    from .due_payments import confirm_agro

    post = request.POST if request.method == 'POST' else None
    due = post is not None and 'action' in post
    if due and (post.getlist('action') != ['pay'] or 'key' in post or 'principal' in post):
        return HttpResponse('Ação inválida. Reabra o título.', status=409)
    if post is not None and (due or title.source in ('expense', 'manual', 'purchase_tax')) and post.getlist('company') != ['2']:
        return HttpResponse('Confira a empresa e reabra o título.', status=409)
    initial = {'revision': title.revision,
               'account': title.account_id if title.account_id and title.account.active else None}
    form = forms.SettlementForm(None if due else post,
        initial=dict(initial, principal=title.remaining, actual=title.remaining))
    due_form = forms.DuePaymentForm(post if due else None, initial=initial, auto_id='due_%s')
    accounts = Account.objects.filter(company_id=2, active=True)
    form.fields['account'].queryset = accounts
    due_form.fields['account'].queryset = accounts
    payment = title.direction == 'PAY'
    permissions = ['core.operate_finance', 'core.pay_titles' if payment else 'core.receive_titles']
    can_pay = request.user.has_perms(permissions)
    can_due = payment and can_pay and all(has_company_permission(request.user, 2, perm) for perm in permissions)
    if post is not None:
        if not can_pay or (due and not can_due):
            raise PermissionDenied
        active = due_form if due else form
        if active.is_valid():
            data = active.cleaned_data.copy()
            account = data.pop('account')
            try:
                if due:
                    confirm_agro(actor=request.user, title_id=pk, account_id=account.pk, revision=data['revision'])
                else:
                    services.settle(actor=request.user, company_id=2, title_id=pk, account_id=account.pk, **data)
            except (ValidationError, IntegrityError) as exc:
                error(active, exc)
            else:
                messages.success(request, f'Pagamento registrado na Agro em {title.due_date:%d/%m/%Y}.'
                                 if due else ('Pagamento registrado na Agro.' if payment else 'Recebimento registrado na Agro.'))
                return redirect('agro_payment', pk=pk)
    from apps.core.models import AuditLog
    events = AuditLog.objects.filter(entity=Title._meta.label, entity_id=str(title.pk),
        operation__in=['cancel_title', 'reschedule_title']).select_related('actor')
    operations = title.operations.select_related('reversal').prefetch_related('entries__account')
    return render(request, 'finance/agro_payment.html', {'title': title, 'form': form,
        'due_form': due_form, 'can_due': can_due and title.due_date >= timezone.localdate(),
        'events': events, 'operations': operations, 'reverse_form': forms.ReverseForm(), 'can_pay': can_pay,
        'can_reverse': request.user.has_perms(['core.operate_finance', 'core.reverse_finance'])})


@login_required
@require_POST
def agro_payment_reverse(request, pk, operation_id):
    title = agro_payment_title(request, pk)
    if title.source in ('expense', 'manual', 'purchase_tax') and request.method == 'POST' and request.POST.getlist('company') != ['2']:
        return HttpResponse('Confira a empresa e reabra o título.', status=409)
    if not request.user.has_perms(['core.operate_finance', 'core.reverse_finance']):
        raise PermissionDenied
    op = get_object_or_404(title.operations, company_id=2, pk=operation_id, kind='SETTLEMENT')
    form = forms.ReverseForm(request.POST)
    if form.is_valid():
        try:
            services.reverse(actor=request.user, company_id=2, pk=op.pk, **form.cleaned_data)
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(request, 'Pagamento estornado na Agro.' if title.direction == 'PAY' else 'Recebimento estornado na Agro.')
    else:
        messages.error(request, 'Informe a data e o motivo do estorno.')
    return redirect('agro_payment', pk=pk)


@login_required
@require_GET
def agro_statement(request, pk):
    from apps.reporting.forms import PeriodForm
    services.require_payment_context(request.user, 2)
    account = get_object_or_404(Account, company_id=2, pk=pk)
    params = request.GET.copy()
    if not any(params.get(key) for key in ('period', 'start', 'end')):
        params['period'] = 'month'
    form = PeriodForm(params)
    form.fields.pop('channel')
    form.fields['category'] = forms.category_filter()
    context = {'account': account, 'form': form}
    if form.is_valid():
        start, end = form.cleaned_data['start'], form.cleaned_data['end']
        entries, initial = selectors.account_statement(account, start, end)
        entries = entries.filter(operation__status='POSTED').select_related('operation__reversal_of__title').order_by('-operation__date','-pk')
        closing = entries.values_list('running_balance', flat=True).first()
        if closing is None:
            closing = account.opening_balance if start < account.opening_date <= end else initial
        if form.cleaned_data['category']:
            entries, _ = selectors.account_statement(account, start, end, category=form.cleaned_data['category'])
            entries = entries.filter(operation__status='POSTED').order_by('-operation__date', '-pk')
        entries = selectors.with_statement_details(entries).select_related('operation__credit_title')
        context.update(initial=initial, closing=closing,
            opens_in_period=start < account.opening_date <= end,
            page=Paginator(entries, 50).get_page(request.GET.get('page')))
    return render(request, 'finance/agro_statement.html', context)


def _agro_cash_form(request):
    form = forms.CashForm(request.GET or {'period': 'next15', 'mode': 'actual'})
    form.fields['account'].queryset = Account.objects.filter(company_id=2, active=True)
    form.fields['account'].empty_label = 'Todas as contas ativas'
    return form


@login_required
@require_GET
@never_cache
@transaction.atomic
def agro_cash_flow(request):
    services.require_payment_context(request.user, 2)
    domain_lock()
    form = _agro_cash_form(request)
    context = {'form': form}
    fmt = request.GET.get("export")
    if fmt and not request.user.has_perm('core.export_finance'):
        raise PermissionDenied
    if fmt is not None and (fmt not in ("pdf", "xlsx") or not form.is_valid()):
        return HttpResponse("Confira o formato e os filtros do fluxo de caixa.", status=400)
    if form.is_valid():
        data = form.cleaned_data
        start, end = data['start'], data['end']
        account_id = data['account'].pk if data['account'] else None
        projected = data['mode'] == 'projected'
        form.data = form.data.copy()
        form.data.update(start=start.isoformat(), end=end.isoformat(), mode=data['mode'])
        if data.get('category'):
            flow = selectors.classified_cash_report(data, company_id=2)
            if fmt:
                from apps.reporting.datasets import classified_dataset
                report = classified_dataset(flow, data)
                report.notes += f' · {data["account"] or "Todas as contas"} · {start:%d/%m/%Y} a {end:%d/%m/%Y}'
                return _agro_export(request, report, fmt, 'agro-classificacoes', data)
            return render(request, 'finance/classified_cash.html', {
                **flow, 'page': Paginator(flow['rows'], 50).get_page(request.GET.get('page')),
                'agro': True, 'form': form})
        rows, unallocated = selectors.daily_cash(start, end, account_id, active_only=True, company_id=2,
                                                include_forecast=projected)
        dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        matrix, days = selectors.cash_matrix(rows, dates, data['mode'])
        if fmt:
            return _export_agro_cash(request, data, days, rows, fmt)
        today = timezone.localdate()
        if start <= today <= end:
            current = sum((r['final'] for r in rows if r['date'] == today), Decimal(0))
        else:
            current = selectors.cash_summary(today, today, account_id, active_only=True, company_id=2)['actual']
        context.update(projected=projected, start=start, end=end, today=today, current=current,
                       days=days, matrix=matrix, closing=days[-1]['balance'])
        if projected and end >= today:
            if account_id is None:
                context['unallocated'] = unallocated
            lines = sorted(selectors.agro_forecasts(end, account_id=account_id), key=lambda t:(t.due_date,t.pk))
            context['page'] = Paginator(lines, 30).get_page(request.GET.get('page'))
    return render(request, 'finance/agro_cash.html', context)


@login_required
@require_GET
@never_cache
@transaction.atomic
def group_cash(request):
    from apps.accounts.company_context import can_read_group_cash
    if not can_read_group_cash(request.user, getattr(request, 'company_scope', None)):
        raise PermissionDenied
    form = forms.CashForm(request.GET or {'period':'next15'})
    for field in ('category', 'mode', 'account'):
        form.fields.pop(field)
    context = {'form':form}
    if form.is_valid():
        domain_lock()
        start, end = form.cleaned_data['start'], form.cleaned_data['end']
        form.data = form.data.copy()
        form.data.update(start=start.isoformat(), end=end.isoformat())
        days = selectors.group_daily_balances(start, end)
        today = timezone.localdate()
        current = (days[(today - start).days] if start <= today <= end
                   else selectors.group_daily_balances(today, today)[0])
        context.update(days=days, current=current, closing=days[-1])
    return render(request, 'finance/group_cash.html', context)


@login_required
@require_GET
@never_cache
def group_bank_status(request):
    from django.http import JsonResponse
    from django.template.loader import render_to_string
    from apps.accounts.company_context import can_read_group_cash
    from apps.integrations.bank_services import balance_badge
    from .models import FinancialAccount
    if not can_read_group_cash(request.user, getattr(request, 'company_scope', None)):
        raise PermissionDenied
    accounts = FinancialAccount.objects.filter(company_id__in=(1,2), active=True).select_related(
        'company').order_by('company_id','name')
    banks = [(account, balance_badge(account)) for account in accounts]
    return JsonResponse(dict(html=render_to_string('finance/group_banks.html', {'banks':banks}),
                             busy=any(b.get('busy') for _, b in banks), badges={}))


def _export_agro_cash(request, data, days, rows, fmt):
    from apps.reporting.datasets import Dataset
    account = data['account']
    mode = 'projetado' if data['mode'] == 'projected' else 'realizado'
    report = Dataset(
        f'Fluxo de caixa {mode} · MVet Agro',
        ['Data', 'Entradas (R$)', 'Saídas (R$)', 'Saldo final (R$)'],
        [[day[k] for k in ('date', 'credits', 'debits', 'balance')] for day in days],
        notes=f"{account or 'Todas as contas ativas'} · {days[0]['date']:%d/%m/%Y} a {days[-1]['date']:%d/%m/%Y}",
        totals={'Entradas': sum(d['credits'] for d in days),
                'Saídas': sum(d['debits'] for d in days), 'Saldo final': days[-1]['balance']})
    keys = ('projected_credits', 'projected_debits', 'projected') if data['mode'] == 'projected' else (
        'credits', 'debits', 'final')
    report.sections = [Dataset('Movimento por conta', ['Data', 'Conta', 'Entradas', 'Saídas', 'Saldo final'],
        [[r['date'], str(r['account'] or 'Sem conta prevista'), *(r[k] for k in keys)] for r in rows])]
    return _agro_export(request, report, fmt, f'agro-fluxo-{mode}-{data["end"]}', data, kind='agro_cash')


def _agro_export(request, report, fmt, filename, data, *, kind=None):
    from apps.core.models import Company
    from apps.core.services import audit
    from apps.reporting.files import pdf, xlsx
    from apps.sales.tax_access import require_agro_configuration

    require_agro_configuration(request.user, 'core.view_finance', 'core.export_finance')
    company = Company.objects.get(pk=2)
    report.notes = f"{company.name} · CNPJ {company.cnpj or 'não informado'} · {report.notes}"
    content = (xlsx if fmt == 'xlsx' else pdf)(report, company.trade_name or company.name, brand='#14532D')
    audit(request.user, company, 'export_report', after={
        'report': kind or filename, 'format': fmt, 'mode': data.get('mode'), 'category': data.get('category'),
        'account': data['account'].pk if data.get('account') else None,
        'start': str(data.get('start') or ''), 'end': str(data.get('end') or '')})
    response = HttpResponse(content, content_type='application/pdf' if fmt == 'pdf' else
                            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{filename}.{fmt}"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
@require_GET
def agro_titles(request):
    services.require_payment_context(request.user, 2)
    form = forms.AgroFilterForm(request.GET or {'status': 'pending'})
    form.fields['account'].queryset = Account.objects.filter(company_id=2)
    fmt = request.GET.get('export')
    if fmt is not None and (fmt not in ('xlsx', 'pdf') or not form.is_valid()):
        return HttpResponse('Confira o formato e os filtros dos títulos.', status=400)
    if fmt and not request.user.has_perm('core.export_finance'):
        raise PermissionDenied
    rows = selectors.agro_title_rows(form.cleaned_data, limit=10001 if fmt else None) if form.is_valid() else []
    if fmt:
        from apps.reporting.datasets import Dataset
        if len(rows) > 10000:
            return HttpResponse('Mais de 10.000 títulos. Reduza o período ou os filtros.', status=400)
        report = Dataset('Contas a pagar e receber · MVet Agro',
            ['Tipo', 'Descrição', 'Favorecido', 'Vencimento', 'Valor', 'Baixado', 'Pendente', 'Situação',
             'Conta prevista', 'Classificação'],
            [[t.get_direction_display(), t.description, t.counterparty_display, t.display_due, t.amount,
              t.settled, t.remaining if t.status == 'OPEN' else Decimal(0), t.display_status,
              str(t.account or ''), t.get_category_display()] for t in rows])
        return _agro_export(request, report, fmt, 'agro-titulos', form.cleaned_data)
    return render(request, 'finance/agro_titles.html', {'form': form, 'page': Paginator(rows, 30).get_page(request.GET.get('page'))})


@login_required
@require_http_methods(['GET', 'POST'])
def agro_title_form(request, pk=None):
    from . import editing
    services.require_payment_context(request.user, 2)
    if pk is not None:
        editing.master(request.user)
    elif not request.user.has_perms(['core.operate_finance', 'core.create_financial_titles']):
        raise PermissionDenied
    post = request.POST if request.method == 'POST' else None
    if post is not None and post.getlist('company') != ['2']:
        return HttpResponse('Empresa alterada. Reabra o título.', status=409)
    title = get_object_or_404(Title, pk=pk, company_id=2, source='manual', status='OPEN') if pk is not None else Title(company_id=2)
    initial = {}
    if pk is None and request.method == 'GET' and request.GET.get('account'):
        account = request.GET['account']
        if not account.isdecimal() or len(account) > 18:
            return HttpResponse('Conta inválida.', status=400)
        initial['account'] = get_object_or_404(Account, pk=account, company_id=2, active=True)
    form = (forms.TitleEditForm if pk is not None else forms.TitleForm)(post, instance=title, initial=initial)
    form.fields['account'].queryset = Account.objects.filter(Q(active=True) | Q(pk=title.account_id), company_id=2)
    if post is not None and form.is_valid():
        data = dict(form.cleaned_data)
        try:
            if pk is None:
                title = services.create_title(actor=request.user, key=data.pop('key'), data=data, company_id=2)
            else:
                title = editing.edit_title(actor=request.user, pk=pk, revision=data.pop('revision'),
                    reason=data.pop('reason'), data=data, company_id=2)
        except (ValidationError, IntegrityError) as exc:
            error(form, exc)
        else:
            return redirect('agro_payment', pk=title.pk)
    return render(request, 'finance/agro_titles.html', {'form':form, 'editing':True, 'pk':pk})


@login_required
@require_POST
def agro_title_cancel(request, pk):
    services.require_payment_context(request.user, 2)
    if request.POST.getlist('company') != ['2']:
        return HttpResponse('Empresa alterada. Reabra o título.', status=409)
    title = get_object_or_404(Title, pk=pk, company_id=2, source__in=('manual','purchase_tax','purchase'))
    if request.POST.getlist('revision') != [str(title.revision)]:
        return HttpResponse('Reabra o título atualizado.', status=409)
    try:
        services.cancel_title(actor=request.user, pk=pk, reason=request.POST.get('reason', ''),
                              company_id=2, revision=title.revision)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    return redirect('agro_payment', pk=pk)


@login_required
@require_http_methods(['GET', 'POST'])
def agro_bank_transfers(request):
    services.require_payment_context(request.user, 2)
    post = request.POST if request.method == 'POST' else None
    can_transfer = request.user.has_perms(['core.operate_finance', 'core.transfer_finance'])
    form = forms.TransferForm(post)
    accounts = Account.objects.filter(company_id=2, active=True)
    for name in ('source', 'destination'):
        form.fields[name].queryset = accounts
    if post is not None:
        if not can_transfer:
            raise PermissionDenied
        if post.getlist('company') != ['2']:
            return HttpResponse('Empresa alterada. Reabra as transferências.', status=409)
        if form.is_valid():
            data = dict(form.cleaned_data)
            try:
                services.transfer(actor=request.user, company_id=2, source_id=data.pop('source').pk,
                                  destination_id=data.pop('destination').pk, **data)
            except (ValidationError, IntegrityError) as exc:
                error(form, exc)
            else:
                return redirect('agro_bank_transfers')
    rows = Operation.objects.filter(company_id=2, kind='TRANSFER').select_related('reversal').prefetch_related('entries__account')
    if request.GET.get('planned'):
        rows = rows.filter(status='PLANNED')
    return render(request, 'finance/agro_bank_transfers.html', {
        'form':form, 'page':Paginator(rows, 30).get_page(request.GET.get('page')),
        'can_transfer':can_transfer, 'today':timezone.localdate(),
        'can_reverse':request.user.has_perms(['core.operate_finance', 'core.reverse_finance'])})


@login_required
@require_POST
def agro_bank_action(request, pk, action):
    services.require_payment_context(request.user, 2)
    if request.POST.getlist('company') != ['2']:
        return HttpResponse('Empresa alterada. Reabra as transferências.', status=409)
    get_object_or_404(Operation, company_id=2, kind='TRANSFER', pk=pk)
    if action not in ('post', 'cancel', 'reverse'):
        return HttpResponse('Ação inválida.', status=400)
    form = forms.ReverseForm(request.POST)
    if action == 'post':
        form.fields.pop('reason')
    if not form.is_valid():
        return HttpResponse('Confira a data e o motivo.', status=400)
    try:
        if action == 'post':
            services.post_transfer(actor=request.user, pk=pk, company_id=2, **form.cleaned_data)
        else:
            services.reverse(actor=request.user, pk=pk, company_id=2,
                             expected_status='PLANNED' if action == 'cancel' else 'POSTED', **form.cleaned_data)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    return redirect('agro_bank_transfers')
