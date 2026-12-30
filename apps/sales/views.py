from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.http import Http404, HttpResponse, JsonResponse
from django.urls import reverse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.cache import never_cache
from .models import Sale, SalesChannel, TaxRule
from .forms import CommissionTerms, SaleForm, Items, MasterItems, CancelForm, ChannelForm, TaxForm, FilterForm, ExtraCosts, MasterExtraCosts, TaxChangeForm
from .services import save_draft, confirm, cancel, save_configuration, EDIT_FIELDS
from .selectors import sale_shortfalls, sales
from .taxes import change_rate, configuration_rules, effective_terms
from apps.core.services import require
from .forms import RecoveryForm, AgroRegisterFilter
from .recovery import recover_sale

def check_read(user):
    if not user.has_perm('core.view_sales'):raise PermissionDenied

def register_owner(request):
    from django.conf import settings
    if not getattr(settings,'COMPANY_CONTEXT_ENABLED',False):
        return 1
    scope = getattr(request, 'company_scope', None)
    if not scope or scope.group or scope.company_ids not in ((1,), (2,)):
        raise PermissionDenied
    return scope.company_ids[0]


@login_required
@never_cache
@require_GET
def sale_list(request):
    check_read(request.user)
    owner = register_owner(request)
    if owner == 2:
        form = AgroRegisterFilter(request.GET)
        rows = sales(form.cleaned_data,company_id=owner) if form.is_valid() else Sale.objects.none()
        return render(request, 'sales/agro_register.html',
            dict(form=form,page=Paginator(rows,30).get_page(request.GET.get('page'))),
            status=400 if form.errors else 200)
    form=FilterForm(request.GET)
    rows=sales(form.cleaned_data) if form.is_valid() else Sale.objects.none()
    return render(request,'sales/list.html',{'form':form,'page':Paginator(rows,30).get_page(request.GET.get('page'))})

@login_required
@permission_required('core.operate_sales',raise_exception=True)
def sale_edit(request,pk=None):
    return _edit(request, pk, 1)


def _edit(request, pk, owner):
    agro = owner == 2
    detail = 'agro_manual_detail' if agro else 'sale_detail'
    queryset = Sale.objects.filter(company_id=owner)
    if agro:
        queryset = queryset.filter(source='manual')
    obj=get_object_or_404(queryset,pk=pk) if pk else None
    if obj and obj.status!='DRAFT':
        messages.error(request,'Somente rascunhos podem ser editados.');return redirect(detail,pk=pk)
    form=SaleForm(request.POST if request.method=='POST' else None,instance=obj,actor=request.user,company_id=owner)
    initial=[{'product':i.product_id,'quantity':i.quantity} for i in obj.items.all()] if obj else []
    item_class=MasterItems if request.user.is_superuser else Items
    formset=item_class(request.POST if request.method=='POST' else None,initial=initial)
    extra_initial=list(obj.extra_costs.values('name','amount')) if obj else []
    extra_class=MasterExtraCosts if request.user.is_superuser else ExtraCosts
    extra_formset=extra_class(request.POST or None,initial=extra_initial,prefix='extras')
    terms_post=request.POST if request.method=='POST' and 'terms-TOTAL_FORMS' in request.POST else None
    terms=CommissionTerms(terms_post,initial=obj.commission_installments if obj else [],prefix='terms')
    if request.method=='POST':
        valid=form.is_valid();items_valid=formset.is_valid();extras_valid=extra_formset.is_valid()
        terms_valid=terms.is_valid() if terms_post is not None else True
        if valid and items_valid and extras_valid and terms_valid:
            try:
                items=[(f.cleaned_data['product'].pk,f.cleaned_data['quantity']) for f in formset if f.cleaned_data and f.cleaned_data.get('product') and not f.cleaned_data.get('DELETE')]
                extras=[(f.cleaned_data['name'],f.cleaned_data['amount']) for f in extra_formset if f.cleaned_data and f.cleaned_data.get('name') and not f.cleaned_data.get('DELETE')]
                term_rows=[{'due_date':str(f.cleaned_data['due_date']),'amount':str(f.cleaned_data['amount'])} for f in terms if f.cleaned_data and not f.cleaned_data.get('DELETE')] if terms_post is not None else None
                sale=save_draft(company_id=owner,actor=request.user,key=form.cleaned_data['key'],data={k:form.cleaned_data[k] for k in EDIT_FIELDS},items=items,sale_id=pk,revision=form.cleaned_data['revision'],extra_costs=extras,commission_installments=term_rows,
                    agro_partner=form.cleaned_data.get('agro_partner'), agro_fixed=form.cleaned_data.get('agro_fixed'))
                messages.success(request,'Rascunho salvo. Revise e confirme para baixar o estoque.')
                return redirect(detail,pk=sale.pk)
            except ValidationError as exc:form.add_error(None,'; '.join(exc.messages))
            except IntegrityError:form.add_error(None,'NF e série já utilizadas. Verifique as vendas cadastradas.')
    labels={str(i.product_id):str(i.product) for i in obj.items.select_related('product')} if obj else {}
    return render(request,'sales/edit.html',{'form':form,'formset':formset,'extra_formset':extra_formset,'commission_terms':terms,'labels':labels,'sale':obj,'agro':agro})

@login_required
@never_cache
@require_GET
def sale_detail(request,pk):
    check_read(request.user)
    owner = register_owner(request)
    if owner == 2:
        sale = get_object_or_404(Sale.objects.select_related('channel','location','created_by',
            'confirmed_by','cancelled_by'), company_id=owner, pk=pk)
        invoice = None
        if sale.source == 'bling' and request.user.has_perm('core.review_bling'):
            from apps.integrations.models import InvoiceImport
            invoice = InvoiceImport.objects.filter(connection_id=owner,sale=sale).first()
        return render(request,'sales/agro_register_detail.html',dict(
            sale=sale,invoice=invoice,items=sale.items.filter(company_id=owner).select_related('product')
                .prefetch_related('partial_returns__operation__reversal'),
            taxes=sale.tax_revisions.filter(company_id=owner,change__company_id=owner).select_related('change__actor'),
            corrections=sale.corrections.filter(company_id=owner).select_related('actor').order_by('-pk')
                if request.user.is_superuser else (),
            recoveries=sale.recoveries.filter(company_id=owner).select_related('actor')
                if request.user.is_superuser else (),
            costs=sale.cost_revisions.filter(company_id=owner).select_related('actor')
                if request.user.has_perm('core.view_costs') else ()))
    sale=get_object_or_404(Sale.objects.select_related('channel','location','created_by','confirmed_by','cancelled_by'),pk=pk,company_id=owner)
    return render(request,'sales/detail.html',{'sale':sale,'items':sale.items.select_related('product'),'cancel_form':CancelForm(),'extra_costs':sale.extra_costs.all(),'tax_revisions':sale.tax_revisions.select_related('change__actor'),'recoveries':sale.recoveries.select_related('actor'),'shortfalls':sale_shortfalls(sale, actor=request.user)})

@login_required
@never_cache
def sale_recover(request,pk):
    if not request.user.is_active or not request.user.is_superuser: raise PermissionDenied
    owner = register_owner(request)
    if request.method == 'POST' and getattr(request, 'company_scope', None):
        if request.POST.getlist('sales_company') != [str(owner)]:
            raise PermissionDenied
    sale=get_object_or_404(Sale,company_id=owner,pk=pk)
    form=RecoveryForm(request.POST or None,initial={'revision':sale.revision,'fees':sale.fees})
    if request.method=='POST' and form.is_valid():
        values=dict(form.cleaned_data)
        try:
            recover_sale(actor=request.user,sale_id=pk,**values)
            messages.success(request,'Venda recuperada com taxa corrigida. Estoque e relatórios atualizados; histórico preservado.')
            return redirect('sale_detail',pk=pk)
        except (ValidationError,IntegrityError) as exc:
            form.add_error(None,'; '.join(exc.messages) if isinstance(exc,ValidationError) else 'A operação mudou ou foi enviada novamente. Reabra a venda para conferir.')
    return render(request,'sales/recover.html',{'sale':sale,'form':form})

@login_required
@never_cache
def sale_correct(request,pk):
    from apps.accounts.access import master
    from .forms import CorrectionForm
    from .corrections import correct_sale,FIELDS
    master(request.user)
    owner = register_owner(request)
    if request.method == 'POST' and getattr(request, 'company_scope', None):
        if request.POST.getlist('sales_company') != [str(owner)]:
            raise PermissionDenied
    sale=get_object_or_404(Sale,company_id=owner,pk=pk)
    if sale.status!='CONFIRMED':
        messages.error(request,'Recupere a venda cancelada ou edite seu rascunho antes de corrigir os valores.')
        return redirect('sale_detail',pk=pk)
    form=CorrectionForm(request.POST or None,instance=sale,initial={'revision':sale.revision})
    if request.method=='POST' and form.is_valid():
        try:
            correct_sale(actor=request.user,sale_id=pk,revision=form.cleaned_data['revision'],key=form.cleaned_data['key'],reason=form.cleaned_data['reason'],values={name:form.cleaned_data[name] for name in FIELDS},channel_id=form.cleaned_data['channel'].pk,location_id=form.cleaned_data['location'].pk,tax_mode=form.cleaned_data['tax_mode'],tax_rate=form.cleaned_data.get('tax_rate'),tax_amount=form.cleaned_data.get('corrected_tax_amount'))
            messages.success(request,'Venda corrigida. Canal, estoque e relatórios atualizados; histórico preservado.')
            return redirect('sale_detail',pk=pk)
        except ValidationError as exc:form.add_error(None,exc)
    return render(request,'sales/correct.html',{'sale':sale,'form':form})

@login_required
@permission_required('core.operate_sales',raise_exception=True)
@require_POST
def sale_confirm(request,pk):
    get_object_or_404(Sale,company_id=1,pk=pk)
    try:
        revision=int(request.POST.get('revision','-1'))
        confirm(actor=request.user,sale_id=pk,revision=revision)
        messages.success(request,'Venda confirmada. Estoque atualizado.')
    except (ValidationError,ValueError) as exc:messages.error(request,'; '.join(exc.messages) if isinstance(exc,ValidationError) else 'Revisão inválida.')
    return redirect('sale_detail',pk=pk)

@login_required
@permission_required('core.operate_sales',raise_exception=True)
@require_POST
def sale_cancel(request,pk):
    get_object_or_404(Sale,company_id=1,pk=pk);form=CancelForm(request.POST)
    if form.is_valid():
        try:
            cancel(actor=request.user,sale_id=pk,reason=form.cleaned_data['reason']);messages.success(request,'Venda cancelada. Movimentos preservados e estoque reposto, quando aplicável.')
        except ValidationError as exc:messages.error(request,'; '.join(exc.messages))
    else:messages.error(request,'Informe o motivo do cancelamento.')
    return redirect('sale_detail',pk=pk)

@login_required
@permission_required('core.view_margins',raise_exception=True)
@never_cache
@require_GET
def sale_result(request,pk):
    owner = register_owner(request)
    if owner == 2:
        check_read(request.user)
    sale=get_object_or_404(Sale,company_id=owner,pk=pk)
    if sale.status=='DRAFT':return JsonResponse({'status':sale.status,'detail':'Custo calculado na confirmação.'})
    result={'status':sale.status,'revenue':str(sale.revenue),'contribution':str(sale.contribution),'margin_percent':str(sale.margin_percent) if sale.margin_percent is not None else None}
    if request.user.has_perm('core.view_costs'):result['cmv']=str(sale.effective_cmv)
    return JsonResponse(result)

def _check_agro_request(request):
    from django.conf import settings
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        raise Http404
    scope = getattr(request, 'company_scope', None)
    if not scope or scope.group or scope.company_ids != (2,):
        raise PermissionDenied
    if request.method == 'POST' and request.POST.getlist('sales_company') != ['2']:
        return HttpResponse('Confira a empresa e recarregue a página.', status=409)


def _tax_setup_target(request, company_id):
    from django.conf import settings
    from apps.accounts.access import master
    from apps.core.models import Company
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        raise Http404
    master(request.user)
    return get_object_or_404(Company.objects.exclude(pk=1), pk=company_id, active=False)


@login_required
def configuration(request, kind, pk=None, company_id=None, agro=False):
    from django.utils import timezone
    from .tax_access import require_tax_management
    choices={'canais':(SalesChannel,ChannelForm,'Canais de venda'),'impostos':(TaxRule,TaxForm,'Regras tributárias')}
    if kind not in choices or (company_id is not None and kind != 'impostos'):
        raise PermissionDenied
    target = _tax_setup_target(request, company_id) if company_id is not None else None
    if agro:
        conflict = _check_agro_request(request)
        if conflict:
            return conflict
    owner_id = 2 if agro else (target.pk if target else 1)
    model, form_class, title = choices[kind]
    today = timezone.localdate()
    if model is TaxRule:
        require_tax_management(request.user, owner_id)
        rows = configuration_rules(owner_id, today)
    else:
        if agro:
            from .forms import AgroChannelForm
            from .tax_access import require_agro_configuration
            require_agro_configuration(request.user, 'core.manage_channels')
            form_class = AgroChannelForm
        else:
            require(request.user,'core.manage_channels')
        rows = model.objects.filter(company_id=owner_id)
    obj = get_object_or_404(rows, pk=pk) if pk is not None else model(company_id=owner_id)
    list_url = reverse('company_tax_rules', args=[owner_id]) if target else reverse('agro_sales_configuration' if agro else 'sales_configuration', args=[kind])
    form = form_class(request.POST if request.method == 'POST' else None, instance=obj)
    if request.method=='POST' and form.is_valid():
        try:
            save_configuration(actor=request.user, model=model, data=form.cleaned_data, pk=pk, company_id=owner_id)
            return redirect(list_url)
        except ValidationError as exc:form.add_error(None,'; '.join(exc.messages))
        except IntegrityError:form.add_error(None,'Cadastro duplicado.')
    page = Paginator(rows,30).get_page(request.GET.get('page'))
    if model is TaxRule:
        bases = dict(model._meta.get_field('base').choices)
        for row in page:
            row.effective_base_label = bases[row.effective_base]
    return render(request,'sales/configuration.html',{'form':form,'kind':kind,'title':title,
        'agro':agro,'setup_company':target,'list_url':list_url,'today':today,
        'page':page})


@login_required
def tax_change(request, pk, company_id=None, agro=False):
    from django.utils import timezone
    from .tax_access import require_tax_management
    target = _tax_setup_target(request, company_id) if company_id is not None else None
    if agro:
        conflict = _check_agro_request(request)
        if conflict:
            return conflict
    owner_id = 2 if agro else (target.pk if target else 1)
    require_tax_management(request.user, owner_id)
    rule = get_object_or_404(TaxRule, pk=pk, company_id=owner_id)
    rate,base,_=effective_terms(rule,timezone.localdate())
    changes = rule.changes.filter(company_id=owner_id)
    latest = changes.order_by('-pk').first()
    form=TaxChangeForm(request.POST if request.method == 'POST' else None,
                       initial={'rate':rate,'base':base,'revision':latest.pk if latest else 0})
    if request.method=='POST' and form.is_valid():
        try:
            change,count=change_rate(actor=request.user,rule_id=pk,company_id=owner_id,**form.cleaned_data)
            if agro:
                messages.success(request, 'Alíquota registrada para a MVet Agro.')
                return redirect('agro_tax_change', pk=pk)
            messages.success(request, 'Alíquota registrada.' if target else f'Alíquota registrada. {count} venda(s) recalculada(s).')
            return redirect('company_tax_change',company_id=owner_id,pk=pk) if target else redirect('tax_change',pk=pk)
        except ValidationError as exc:form.add_error(None,'; '.join(exc.messages))
    list_url = reverse('company_tax_rules', args=[owner_id]) if target else reverse('agro_sales_configuration' if agro else 'sales_configuration', args=['impostos'])
    return render(request,'sales/tax_change.html',{'form':form,'rule':rule,'rate':rate,
        'agro':agro,'setup_company':target,'list_url':list_url,'today':timezone.localdate(),'changes':changes.select_related('actor')})


@login_required
@never_cache
def sale_correct_cost(request, pk, agro=False):
    from django.core import signing
    from apps.accounts.access import master
    from .forms import CostCorrectionForm
    from .cost_corrections import correct_cost, preview
    master(request.user)
    manual_route = agro
    agro = manual_route or register_owner(request) == 2
    detail = 'agro_manual_detail' if manual_route else 'sale_detail'
    if agro:
        from .tax_access import require_agro_configuration
        require_agro_configuration(request.user, 'core.view_sales', 'core.view_costs')
        conflict = _check_agro_request(request)
        if conflict:
            return conflict
        rows = Sale.objects.filter(company_id=2)
        sale = get_object_or_404(rows.filter(source='manual') if manual_route else rows, pk=pk)
    else:
        sale = get_object_or_404(Sale, company_id=1, pk=pk)
    if sale.status != 'CONFIRMED':
        messages.error(request, 'Somente vendas confirmadas admitem correção de CMV.')
        return redirect(detail, pk=pk)
    form = CostCorrectionForm(request.POST if request.method == 'POST' else None,
                              sale=sale, initial={'revision': sale.revision})
    context = {'sale': sale, 'form': form, 'agro': agro, 'detail_url': detail,
               'cost_url': 'agro_manual_cost' if manual_route else 'sale_correct_cost'}
    if request.method == 'POST' and form.is_valid():
        try:
            costs = form.costs()
            payload = dict(sale=pk, actor=request.user.pk, revision=form.cleaned_data['revision'],
                           key=str(form.cleaned_data['key']), reason=form.cleaned_data['reason'],
                           costs={str(k): str(v) for k, v in costs.items()})
            if request.POST.get('confirm'):
                signed = signing.loads(request.POST.get('preview_token', ''), salt='sale-cost-preview', max_age=1800)
                if signed != payload:
                    raise ValidationError('Os valores mudaram. Gere uma nova prévia.')
                correct_cost(actor=request.user, sale_id=pk, revision=form.cleaned_data['revision'],
                             key=form.cleaned_data['key'], reason=form.cleaned_data['reason'], costs=costs, agro=agro)
                messages.success(request, 'CMV corrigido nos resultados. Histórico preservado; estoque atual não foi alterado.')
                return redirect(detail, pk=pk)
            if sale.revision != form.cleaned_data['revision']:
                raise ValidationError('A venda mudou. Reabra a página.')
            before, after = preview(sale, costs)
            from decimal import Decimal
            new_contribution = sale.contribution + sale.effective_cmv - Decimal(after['total'])
            if agro and hasattr(sale, 'agro_plan'):
                from copy import copy
                from apps.commissions.agro import calculate
                projected = copy(sale)
                projected.cmv_adjustment = Decimal(after['total']) - sale.cmv
                projected.commission = calculate(projected, sale.agro_plan.contract)
                new_contribution = projected.contribution
            context.update(preview_rows=list(zip(before['items'], after['items'])),
                           before_total=before['total'], after_total=after['total'],
                           new_contribution=new_contribution,
                           preview_token=signing.dumps(payload, salt='sale-cost-preview'))
        except signing.BadSignature:
            form.add_error(None, 'Prévia ausente ou expirada. Gere uma nova prévia antes de confirmar.')
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, 'sales/correct_cost.html', context)
