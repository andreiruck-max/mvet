from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from functools import wraps
from django.http import HttpResponse, JsonResponse
from django.core import signing
from django.utils import timezone
from uuid import uuid4
from decimal import Decimal
from datetime import date
from apps.accounts.access import master
from . import editing, bulk
from django.shortcuts import get_object_or_404, render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_GET
from .models import Expense, ChartOfAccount, ClassificationRule
from . import forms, services, selectors


def company_expense(view):
    @wraps(view)
    def checked(request, *args, company_id=1, **kwargs):
        if company_id == 2:
            services.require_owner(request.user, 2)
            if request.method == 'POST' and request.POST.getlist('company') != ['2']:
                return HttpResponse('Confira a empresa selecionada e reabra a página.', status=409)
        return view(request, *args, company_id=company_id, **kwargs)
    return checked


def detail_url(company_id):
    return 'agro_expense_detail' if company_id == 2 else 'expense_detail'


def check_read(user):
    if not(user.has_perm('core.operate_expenses') or user.has_perm('core.view_expense_reports')):raise PermissionDenied


def form_error(form,exc):
    form.add_error(None,'; '.join(exc.messages) if isinstance(exc,ValidationError) else 'Registro duplicado ou inconsistente; reabra para conferir.')


@login_required
def expense_list(request):
    check_read(request.user);form=forms.FilterForm(selectors.list_filters(request.GET))
    rows=selectors.ledger(form.cleaned_data) if form.is_valid() else []
    return render(request,'expenses/list.html',{'export_query':selectors.export_query(request.GET, 1),'today':timezone.localdate(),'can_bulk':all(request.user.has_perm(p) for p in ['core.operate_expenses','core.operate_finance','core.pay_titles']),'form':form,'summary':selectors.ledger_summary(rows) if request.user.has_perm('core.view_expense_reports') else None,'page':Paginator(rows,30).get_page(request.GET.get('page'))})


@login_required
@permission_required('core.operate_expenses',raise_exception=True)
@company_expense
def expense_new(request,company_id=1):
    form=forms.ExpenseForm(request.POST or None, company_id=company_id, actor=request.user)
    category=request.GET.get('category','')
    if request.method=='GET' and category.isascii() and category.isdecimal() and len(category)<18:
        if form.fields['category'].queryset.filter(pk=int(category)).exists():form.initial['category']=int(category)
    if request.method=='POST' and form.is_valid():
        data=dict(form.cleaned_data);key=data.pop('key')
        try:
            obj=services.create_expense(actor=request.user,key=key,data=data,company_id=company_id)
            messages.success(request,'Despesa registrada por competência. O pagamento continua separado no financeiro.')
            return redirect(detail_url(company_id),pk=obj.pk)
        except (ValidationError,IntegrityError) as exc:form_error(form,exc)
    return render(request,'expenses/form.html',{'agro':company_id == 2,'title':'Nova despesa','form':form,'expense_form':True,'button':'Registrar despesa','help':'Registre a competência e o vencimento; o pagamento é feito no financeiro. Fornecedor e favorecido são opcionais. Compra de estoque, principal de dívida e abertura não são despesas.'})


@login_required
@company_expense
def expense_detail(request,pk,company_id=1):
    check_read(request.user)
    obj=get_object_or_404(Expense.objects.filter(company_id=company_id).select_related('title','category','supplier','recurrence_of'),pk=pk)
    history=Paginator(obj.revisions.select_related('actor').order_by('-number'),20).get_page(request.GET.get('page'))
    show_bank = company_id == 1 or request.user.has_perm('core.view_finance')
    for entry in history:
        entry.changes = revision_changes(entry, show_bank=show_bank)
    agro = company_id == 2
    return render(request, 'expenses/detail.html', {
        'expense': obj, 'agro': agro, 'history': history,
        'edit_url': 'agro_expense_update' if agro else 'expense_edit',
        'classify_url': 'agro_expense_classify' if agro else 'expense_classify',
        'recurrence_url': 'agro_expense_recurrence' if agro else 'expense_recurrence',
        'stop_url': 'agro_expense_stop' if agro else 'expense_stop',
        'cancel_url': 'agro_expense_cancel' if agro else 'expense_cancel',
        'reclassify': forms.ReclassifyForm(company_id=company_id, initial={
            'category':obj.category_id, 'cost_center':obj.cost_center, 'revision':obj.revision}),
        'cancel': forms.AgroCancelForm(initial={'revision':obj.revision}) if agro else forms.CancelForm(),
    })


@login_required
@permission_required('core.operate_expenses',raise_exception=True)
@require_POST
@company_expense
def expense_action(request,pk,action,company_id=1):
    get_object_or_404(Expense,company_id=company_id,pk=pk)
    if action == 'classify':
        form = forms.ReclassifyForm(request.POST, company_id=company_id)
    else:
        form = (forms.AgroCancelForm if company_id == 2 else forms.CancelForm)(request.POST)
    if action=='stop':
        try:
            services.stop_recurrence(actor=request.user,pk=pk,company_id=company_id)
            messages.success(request,'Novas ocorrências desabilitadas. As existentes foram preservadas.')
        except ValidationError as exc:messages.error(request,'; '.join(exc.messages))
        return redirect(detail_url(company_id),pk=pk)
    if form.is_valid():
        try:
            if action=='classify':services.reclassify(actor=request.user,pk=pk,company_id=company_id,**form.cleaned_data)
            else:services.cancel_expense(actor=request.user,pk=pk,company_id=company_id,**form.cleaned_data)
            messages.success(request,'Alteração registrada com histórico.');return redirect(detail_url(company_id),pk=pk)
        except (ValidationError,IntegrityError) as exc:form_error(form,exc)
    return render(request,'expenses/form.html',{'agro':company_id == 2,'title':'Revisar despesa','form':form,'button':'Confirmar'},status=400)


@login_required
@permission_required('core.manage_expense_rules',raise_exception=True)
def configuration_list(request):
    return render(request,'expenses/configuration.html',{'categories':Paginator(ChartOfAccount.objects.filter(company_id=1).select_related('parent'),40).get_page(request.GET.get('categories_page')),'rules':Paginator(ClassificationRule.objects.filter(company_id=1).select_related('category'),30).get_page(request.GET.get('rules_page'))})


@login_required
@permission_required('core.manage_expense_rules',raise_exception=True)
@company_expense
def configuration_edit(request,kind,pk=None,company_id=1):
    model,formclass,service=(ChartOfAccount,forms.CategoryForm,services.save_category) if kind=='category' else (ClassificationRule,forms.RuleForm,services.save_rule)
    obj=get_object_or_404(model,company_id=company_id,pk=pk) if pk else None
    form=formclass(request.POST or None,instance=obj,company_id=company_id)
    if request.method=='POST' and form.is_valid():
        try:
            service(actor=request.user,data=form.cleaned_data,pk=pk,company_id=company_id)
            messages.success(request,'Configuração salva. Despesas anteriores foram preservadas.')
            return redirect('agro_chart' if company_id == 2 else 'expense_configuration')
        except (ValidationError,IntegrityError) as exc:form_error(form,exc)
    return render(request,'expenses/form.html',{'agro':company_id == 2,'title':'Categoria do plano de contas' if kind=='category' else 'Regra de classificação','form':form,'button':'Salvar configuração','help':'Códigos: 04, 04.01, 04.01.01. Categorias agrupadoras não recebem lançamentos. Regras seguem prioridade crescente e, em empate, ordem de cadastro; seleção manual prevalece.'})


def accrual_projection(request):
    from apps.reporting.dashboard_scope import dashboard_company
    owner = dashboard_company(request.user)
    services.require_owner(request.user, owner, 'core.view_expense_reports')
    query = request.GET or {'period': 'month', 'status': 'active'}
    form = (forms.AgroExpenseFilter if owner == 2 else forms.FilterForm)(query)
    groups, totals = [], {}
    if form.is_valid():
        groups, totals = selectors.expense_report(form.cleaned_data, company_id=owner)
    return owner, form, groups, totals


@login_required
@permission_required('core.view_expense_reports', raise_exception=True)
@require_GET
@never_cache
def report(request):
    owner, form, groups, totals = accrual_projection(request)
    return render(request, 'expenses/report.html', dict(
        form=form, groups=groups, totals=totals, agro=owner == 2,
        ledger_url='agro_expenses' if owner == 2 else 'expenses',
        export_query=selectors.export_query(request.GET, owner, accrual=True)),
        status=400 if form.errors else 200)


@login_required
@permission_required('core.view_expense_reports', raise_exception=True)
@require_GET
@never_cache
def report_api(request):
    _, form, groups, totals = accrual_projection(request)
    if form.errors:
        return JsonResponse({'errors':form.errors.get_json_data()}, status=400)
    return JsonResponse({'categories':[{**r,'amount':str(r['amount'])} for r in groups],
                         'totals':{k:str(v) for k,v in totals.items()}})


@login_required
@permission_required('core.operate_expenses',raise_exception=True)
@company_expense
def recurrence(request,pk,company_id=1):
    obj=get_object_or_404(Expense.objects.filter(company_id=company_id).select_related('title','category','supplier'),pk=pk)
    if company_id == 2:
        services.require_owner(request.user, 2, 'core.manage_recurrence')
    form=forms.RecurrenceForm(request.POST or None);rows=[]
    if request.method=='POST' and form.is_valid():
        try:
            if request.POST.get('action')=='confirm':
                created=services.generate_recurrence(actor=request.user,pk=pk,company_id=company_id,months=form.cleaned_data['months'],preview_hash=form.cleaned_data['preview_hash'])
                messages.success(request,f'{len(created)} despesas geradas. Ocorrências existentes não foram duplicadas.')
                return redirect(detail_url(company_id),pk=pk)
            rows,hash_value=services.recurrence_preview(obj,form.cleaned_data['months'])
            form=forms.RecurrenceForm(initial={'months':form.cleaned_data['months'],'preview_hash':hash_value})
        except (ValidationError,IntegrityError) as exc:form_error(form,exc)
    return render(request,'expenses/recurrence.html',{'agro':company_id == 2,'expense':obj,'form':form,'rows':rows})


@login_required
@company_expense
def expense_edit(request,pk,company_id=1):
    master(request.user)
    obj=get_object_or_404(Expense.objects.filter(company_id=company_id).select_related('title'),pk=pk)
    form=forms.ExpenseEditForm(request.POST if request.method=='POST' else None,instance=obj,company_id=company_id,actor=request.user)
    if request.method=='POST' and form.is_valid():
        data=dict(form.cleaned_data)
        revision=data.pop('revision');title_revision=data.pop('title_revision');reason=data.pop('reason')
        try:
            editing.edit_expense(actor=request.user,pk=pk,company_id=company_id,revision=revision,title_revision=title_revision,reason=reason,data=data)
            messages.success(request,'Despesa atualizada com histórico. Pagamentos existentes foram preservados.')
            return redirect(detail_url(company_id),pk=pk)
        except (ValidationError,IntegrityError) as exc:form_error(form,exc)
    return render(request,'expenses/form.html',{'agro':company_id == 2,'title':'Editar despesa','form':form,'expense_form':True,'button':'Salvar alterações',
        'help':'A edição altera esta despesa e sua obrigação. Pagamentos já realizados permanecem no histórico; o valor não pode ser menor que o principal liquidado. Alterar a conta prevista não transfere pagamentos anteriores. Ocorrências já geradas não são alteradas.'},status=400 if request.method=='POST' else 200)


def revision_changes(entry, *, show_bank=True):
    labels={'description':'Descrição','amount':'Valor','document_date':'Documento','competence':'Competência',
        'supplier_id':'Fornecedor (ID)','counterparty':'Favorecido','category_snapshot':'Categoria',
        'cost_center':'Centro de custo','notes':'Observação','recurrence_enabled':'Recorrência',
        'due_date':'Vencimento','account_id':'Conta prevista (ID)'}
    if not show_bank:
        labels.pop('account_id')
    result=[]
    for section in ['expense','title'] if 'expense' in entry.before else [None]:
        before=entry.before.get(section) or {} if section else entry.before
        after=entry.after.get(section) or {} if section else entry.after
        for field,label in labels.items():
            if section=='title' and field not in ['due_date','account_id']:continue
            if before.get(field)==after.get(field):continue
            def display(value):
                if field=='category_snapshot':return ' / '.join(n['code']+' '+n['name'] for n in (value or {}).get('path',[])) or 'A classificar'
                if isinstance(value,bool):return 'Sim' if value else 'Não'
                if field in ['document_date','competence','due_date'] and value:return date.fromisoformat(value).strftime('%d/%m/%Y')
                if field=='amount' and value:return 'R$ '+format(Decimal(value),',.2f').replace(',','_').replace('.',',').replace('_','.')
                return value if value is not None and value!='' else '—'
            result.append((label,display(before.get(field)),display(after.get(field))))
    return result


@login_required
@require_POST
@company_expense
def expense_bulk_payment(request, company_id=1):
    bulk.check_access(request.user, company_id)
    agro = company_id == 2
    salt = 'expenses.bulk.agro' if agro else 'expenses.bulk'
    if request.POST.get('action')=='confirm':
        try:
            payload=signing.loads(request.POST.get('preview',''),salt=salt,max_age=1800)
            if payload['actor']!=request.user.pk:raise signing.BadSignature()
            operations=bulk.settle_batch(actor=request.user,key=payload['key'],rows=payload['rows'],
                account_id=payload['account'],company_id=company_id,date=date.fromisoformat(payload['date']))
            messages.success(request,f'{len(operations)} despesas baixadas na conta e data selecionadas. Categorias preservadas.')
            return redirect('agro_expenses' if agro else 'expenses')
        except signing.BadSignature:
            error='Conferência inválida ou expirada. Selecione as despesas novamente.'
        except (ValidationError,IntegrityError) as exc:
            error='; '.join(exc.messages) if isinstance(exc,ValidationError) else 'Não foi possível concluir o lote. Nenhuma baixa nova foi gravada; confira novamente.'
        return render(request,'expenses/bulk.html',{'agro':agro,'error':error},status=400)
    form=forms.BulkPaymentForm(request.POST if request.POST.get('action')=='review' else None)
    if agro:
        from apps.finance.models import FinancialAccount
        form.fields['account'].queryset = FinancialAccount.objects.filter(company_id=2, active=True)
    try:
        raw_ids=request.POST.getlist('expense_ids')
        purchase_ids=set(request.POST.getlist('purchase_titles'))
        if len(raw_ids)+len(purchase_ids)>100 or any(not pk.isascii() or not pk.isdecimal() or len(pk)>18 or int(pk)<1 for pk in [*raw_ids,*purchase_ids]):
            raise ValidationError('Seleção inválida: use até 100 despesas.')
        ids=[int(pk) for pk in raw_ids]
        rows=bulk.selection(ids, [int(pk) for pk in purchase_ids], company_id=company_id)
    except (ValueError,ValidationError) as exc:
        return render(request,'expenses/bulk.html',{'agro':agro,'error':'; '.join(exc.messages) if isinstance(exc,ValidationError) else 'Seleção inválida.'},status=400)
    token=None
    if request.POST.get('action')=='review' and form.is_valid():
        # Validate dates without writing; authoritative checks run again at confirmation.
        from apps.core.models import Company
        selected_date=form.cleaned_data['date'];account=form.cleaned_data['account']
        if selected_date<max(Company.objects.get(pk=company_id).cutover_date,account.opening_date,max(obj.document_date for obj in rows)):
            form.add_error('date','Data anterior ao corte, à abertura da conta ou ao documento de uma despesa.')
        else:
            token=signing.dumps({'actor':request.user.pk,'key':str(uuid4()),'rows':bulk.preview_rows(rows),
                                'account':account.pk,'date':selected_date.isoformat()},salt=salt)
    return render(request,'expenses/bulk.html',{'agro':agro,'form':form,'rows':rows,'total':sum((obj.title.remaining for obj in rows),Decimal(0)),
        'preview':token,'future':form.is_bound and form.is_valid() and form.cleaned_data['date']>timezone.localdate()})


@login_required
def purchase_allocation(request, pk, company_id=1):
    from apps.purchases import expense_classification
    from apps.core.models import AuditLog
    master(request.user)
    agro = company_id == 2
    if agro:
        scope = getattr(request,'company_scope',None)
        if not scope or scope.group or scope.company_ids != (2,):
            raise PermissionDenied
        if request.method == 'POST' and request.POST.getlist('company') != ['2']:
            from django.http import HttpResponse
            return HttpResponse('Reabra a despesa no contexto da Agro.',status=409)
    item = get_object_or_404(expense_classification.editable_items(company_id), pk=pk)
    form_class = forms.AgroAllocationForm if agro else forms.PurchaseAllocationForm
    form = form_class(request.POST or None, initial=expense_classification.classification(item))
    if request.method == 'POST' and form.is_valid():
        try:
            expense_classification.correct(actor=request.user,item_id=pk,company_id=company_id,**form.cleaned_data)
        except ValidationError as exc:
            form_error(form,exc)
        else:
            messages.success(request,'Categoria e competência atualizadas.')
            if agro:
                from django.urls import reverse
                return redirect(reverse('agro_expenses') + f'?invoice={item.purchase_id}&period=&status=all')
            return redirect('purchase_detail',pk=item.purchase_id)
    history = AuditLog.objects.filter(entity=item._meta.label,entity_id=str(pk),
        operation='purchase_expense_classification').select_related('actor')
    return render(request,'expenses/purchase_classification.html',dict(form=form, item=item, history=history, agro=agro))


@login_required
@permission_required('core.manage_expense_rules', raise_exception=True)
def agro_chart(request, pk=None):
    from .chart import install_agro_chart
    from django.http import HttpResponse, HttpResponseNotAllowed
    scope = getattr(request, 'company_scope', None)
    if not scope or scope.group or scope.company_ids != (2,):
        raise PermissionDenied
    if request.method not in ('GET', 'POST'):
        return HttpResponseNotAllowed(['GET', 'POST'])
    if request.method == 'POST' and request.POST.getlist('company') != ['2']:
        return HttpResponse('Confira a empresa selecionada e reabra a página.', status=409)
    accounts = ChartOfAccount.objects.filter(company_id=2)
    obj = get_object_or_404(accounts, pk=pk) if pk else ChartOfAccount(company_id=2)
    if request.method == 'POST' and not pk and request.POST.get('action') == 'install':
        try:
            count = install_agro_chart(request.user)
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f'Plano da Agro atualizado. Categorias criadas: {count}.')
        return redirect('agro_chart')
    form = forms.CategoryForm(request.POST if request.method == 'POST' else None, instance=obj, company_id=2)
    if request.method == 'POST' and form.is_valid():
        try:
            services.save_category(actor=request.user, data=form.cleaned_data, pk=pk, company_id=2)
        except (ValidationError, IntegrityError) as exc:
            form_error(form, exc)
        else:
            messages.success(request, 'Categoria da Agro salva.')
            return redirect('agro_chart')
    rules = ClassificationRule.objects.filter(company_id=2).select_related('category').order_by('priority', 'pk')
    return render(request, 'expenses/agro_chart.html', {
        'form':form, 'editing':bool(pk), 'accounts':accounts,
        'rules': Paginator(rules, 30).get_page(request.GET.get('rules_page'))})


@login_required
@require_GET
def agro_expenses(request):
    services.require_owner(request.user, 2)
    check_read(request.user)
    form = forms.AgroExpenseFilter(selectors.list_filters(request.GET))
    rows = selectors.ledger(form.cleaned_data, company_id=2) if form.is_valid() else []
    summary = selectors.ledger_summary(rows)
    return render(request, 'expenses/agro_list.html', {
        'form': form, 'page': Paginator(rows, 40).get_page(request.GET.get('page')),
        'can_bulk': request.user.has_perms(['core.operate_expenses', 'core.view_finance',
                                            'core.operate_finance', 'core.pay_titles']),
        'export_query': selectors.export_query(request.GET, 2),
        'amount': summary['total'], 'paid': summary['settled'], 'pending': summary['pending'],
        'summary': summary})
