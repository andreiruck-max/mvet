from apps.inventory.models import StockBalance
from urllib.parse import urlencode
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum, F, Count
from datetime import timedelta
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from apps.inventory.services import domain_lock
from apps.products.models import Product
from apps.finance.selectors import cash_summary
from apps.finance.models import FinancialTitle
from . import forms, selectors
from .dashboard_scope import dashboard_company
from .dashboard_detail import purchases as dashboard_purchases
from django.views.decorators.cache import never_cache
from .datasets import metrics_for, sales_dataset

def bind(request,cls, **kwargs):
    form=cls(request.GET or {'period':'month'}, **kwargs)
    valid=form.is_valid()
    if valid:
        data = form.data.copy()
        for field in ('start', 'end'):
            if form.cleaned_data.get(field): data[field] = form.cleaned_data[field].isoformat()
        form.data = data
    return form,form.cleaned_data if valid else None

def links(d):
    if not d:return ''
    return urlencode({'start':d['start'].isoformat(),'end':d['end'].isoformat()})

@login_required
@permission_required('core.view_dashboard',raise_exception=True)
@require_GET
@transaction.atomic
@never_cache
def dashboard(request):
    company_id = dashboard_company(request.user)
    domain_lock()
    form, d = bind(request, forms.DashboardPeriodForm, company_id=company_id)
    ctx = {'form':form, 'dashboard_company':company_id, 'agro':company_id == 2}
    if d:
        ctx.update(totals=metrics_for(request.user,selectors.sales_summary(selectors.sale_rows(d, company_id=company_id))),channels=[metrics_for(request.user,r) for r in selectors.channel_summary(d, company_id=company_id)],dates=links(d),channel=d.get('channel'),range=d)
        if request.user.has_perm('core.view_dre'):ctx['dre']=selectors.dre({**d, 'channel': None}, company_id=company_id)
        if request.user.has_perm('core.view_purchase_reports'):
            ctx['purchases'] = dashboard_purchases(d,company_id).aggregate(amount=Sum('total'),count=Count('pk'))
        if request.user.has_perm('core.view_costs'):ctx['stock']=StockBalance.objects.filter(company_id=company_id).aggregate(value=Sum('value'))['value'] or 0
        if request.user.has_perm('core.view_finance'):
            today=timezone.localdate();horizon=today+timedelta(days=30)
            ctx['forecast_dates']=links({'start':today,'end':horizon})
            ctx['cash_today']=cash_summary(today,today, company_id=company_id)['actual']
            projection=cash_summary(today,horizon, company_id=company_id)
            ctx['cash_projected']=projection['projected']
            ctx['unallocated']=projection['unallocated']
            ctx['overdue']=FinancialTitle.objects.filter(company_id=company_id,direction='PAY',status='OPEN',due_date__lt=today).aggregate(value=Sum(F('amount')-F('settled')))['value'] or selectors.ZERO
            ctx['payables']=selectors.payable_totals(selectors.payables({**d,'status':'pending'}, company_id=company_id))
    from apps.core.models import DashboardPreference
    ctx['card_order'] = DashboardPreference.objects.filter(user=request.user, company_id=company_id).values_list('card_order',flat=True).first() or []
    template='reporting/dashboard.html'
    return render(request,template,ctx,status=200 if d else 400)

@login_required
@permission_required('core.view_sales_report',raise_exception=True)
@require_GET
@never_cache
@transaction.atomic
def sales_sheet(request):
    domain_lock()
    owner = dashboard_company(request.user)
    form, d = bind(request, forms.SalesForm, company_id=owner)
    ctx = {'form': form, 'agro': owner == 2}
    if d:
        params = form.data.copy()
        params.pop('page', None)
        params.pop('scope', None)
        params['period'] = ''
        params['report_owner'] = str(owner)
        ctx['export_query'] = params.urlencode() if hasattr(params, 'urlencode') else urlencode(params)
        # Company cards describe the period, independently of the selected channel/NF.
        company_data = {**d, 'channel': None, 'q': '', 'status': 'CONFIRMED'}
        ctx['company_totals'] = metrics_for(request.user, selectors.sales_summary(selectors.sale_rows(company_data, company_id=owner)))
        from apps.sales.models import SalesChannel
        channel_values = {row['id']:row for row in selectors.channel_summary(company_data, company_id=owner)}
        ctx['channels'] = [metrics_for(request.user, channel_values.get(channel.pk, dict(id=channel.pk,name=channel.name,**selectors.metrics({})))) for channel in SalesChannel.objects.filter(company_id=owner,active=True)]
        ctx['channels'].sort(key=lambda row: (-row['revenue'], row['name'].casefold()))
        rows = selectors.sale_rows(d, company_id=owner).order_by(
            'channel__name', 'channel_id', d.get('sort') or 'date',
            'invoice_length', 'invoice_number', 'invoice_series', 'pk').prefetch_related('items__product')
        page = Paginator(rows, 50).get_page(request.GET.get('page'))
        groups = []
        for sale in page:
            if not groups or groups[-1]['id'] != sale.channel_id:
                channel_rows = rows.filter(channel_id=sale.channel_id)
                groups.append({'id': sale.channel_id, 'name': str(sale.channel or 'Sem canal'), 'rows': [],
                               'totals': metrics_for(request.user, selectors.sales_summary(channel_rows))})
            groups[-1]['rows'].append(sale)
        from .sales_sheet import columns, decorate
        cols=columns(request.user,rows,company_id=owner);decorate(groups,cols,rows)
        ctx.update(page=page, groups=groups, columns=cols, totals=metrics_for(request.user, selectors.sales_summary(rows)))
    return render(request,'reporting/sales.html',ctx,status=200 if d else 400)

@login_required
@permission_required('core.view_dre',raise_exception=True)
@require_GET
@never_cache
@transaction.atomic
def dre(request):
    from .drilldown import monthly_lines
    owner = dashboard_company(request.user)
    domain_lock()
    form, d = bind(request, forms.DashboardPeriodForm, company_id=owner)
    report, months, rows = monthly_lines(d, request.user.is_superuser, company_id=owner) if d else (None, [], [])
    ctx = dict(form=form, report=report, range=d, lines=rows, months=months, agro=owner == 2,
               columns=[('MVet Agro', report)] if owner == 2 and report else [])
    if d:
        ctx['export_query'] = links(d) + '&report_owner=' + str(owner)
        if d.get('channel'):
            ctx['export_query'] += '&channel=' + str(d['channel'].pk)
    return render(request, 'reporting/dre.html', ctx, status=200 if d else 400)

@login_required
@require_GET
@never_cache
@transaction.atomic
def dre_sources(request):
    from apps.accounts.access import master
    from .drilldown import sources
    master(request.user)
    owner = dashboard_company(request.user)
    agro = owner == 2
    domain_lock()
    form, d = bind(request, forms.DashboardPeriodForm, company_id=owner)
    ctx = dict(form=form, agro=agro)
    if d:
        spec, rows, total = sources(request.GET.get('source', ''), d, company_id=owner)
        back_params = {'start': d['start'].isoformat(), 'end': d['end'].isoformat()}
        if d.get('channel'):
            back_params['channel'] = d['channel'].pk
        path = (spec.get('snapshot') or {}).get('path', [])
        new_expense = reverse('agro_expense_new' if agro else 'expense_new')
        if path:
            new_expense += '?' + urlencode({'category': path[-1]['id']})
        ctx.update(label=spec['label'], page=Paginator(rows, 50).get_page(request.GET.get('page')),
                   total=total, range=d, new_expense=new_expense,
                   back=reverse('agro_dre' if agro else 'dre')+'?'+urlencode(back_params))
    return render(request,'reporting/dre_sources.html',ctx,status=200 if d else 400)

@login_required
@permission_required('core.view_finance',raise_exception=True)
@require_GET
@never_cache
@transaction.atomic
def purchase_payables(request):
    domain_lock()
    owner = dashboard_company(request.user)
    params = request.GET.copy()
    params.pop('page', None)
    form = forms.PayablesForm(params or {'period':'future', 'status':'all'})
    d = form.cleaned_data if form.is_valid() else None
    ctx = {'form': form, 'agro': owner == 2}
    if d:
        params['report_owner'] = str(owner)
        ctx['export_query'] = params.urlencode()
        rows=selectors.payables(d, company_id=owner)
        months,suppliers=selectors.payable_groups(rows)
        rows=rows.prefetch_related('purchase_installment__purchase__items','purchase_installment__purchase__installments')
        ctx.update(page=Paginator(rows,50).get_page(request.GET.get('page')),totals=selectors.payable_totals(rows),months=months,suppliers=suppliers)
    return render(request,'reporting/payables.html',ctx,status=200 if d else 400)

@login_required
@permission_required('core.view_dashboard',raise_exception=True)
@require_GET
@transaction.atomic
@never_cache
def dashboard_api(request):
    company_id = dashboard_company(request.user)
    domain_lock()
    form,d=bind(request, forms.DashboardPeriodForm, company_id=company_id)
    if not d:return JsonResponse({'errors':form.errors.get_json_data()},status=400)
    return JsonResponse({'start':d['start'],'end':d['end'],'sales':metrics_for(request.user,selectors.sales_summary(selectors.sale_rows(d, company_id=company_id))),'channels':[metrics_for(request.user,r) for r in selectors.channel_summary(d, company_id=company_id)]})

@login_required
@permission_required('core.view_dre',raise_exception=True)
@require_GET
@never_cache
@transaction.atomic
def dre_api(request):
    owner = dashboard_company(request.user)
    domain_lock()
    form, data = bind(request, forms.DashboardPeriodForm, company_id=owner)
    if not data:
        return JsonResponse({'errors': form.errors.get_json_data()}, status=400)
    return JsonResponse(selectors.dre(data, company_id=owner))


@login_required
@permission_required('core.view_dashboard', raise_exception=True)
@require_POST
def dashboard_order(request):
    import json
    from apps.core.models import DashboardPreference
    company_id = dashboard_company(request.user)
    allowed = {'revenue','cmv','before_tax','contribution','tax','result','expenses','purchases','cash','forecast','payables','stock'}
    try:
        data = json.loads(request.body)
        if getattr(request, 'company_scope', None) and isinstance(data, dict) and data.get('company') != str(company_id):
            return JsonResponse({'error':'Empresa alterada. Reabra os indicadores.'}, status=409)
        order = data.get('order') if isinstance(data, dict) else None
        if not isinstance(order, list) or len(order) > len(allowed) or any(not isinstance(key, str) or key not in allowed for key in order) or len(set(order)) != len(order):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'error':'Ordem de cartões inválida.'}, status=400)
    DashboardPreference.objects.update_or_create(user=request.user, company_id=company_id, defaults={'card_order':order})
    return JsonResponse({'saved':True})


@login_required
@permission_required('core.view_dashboard', raise_exception=True)
@require_GET
@transaction.atomic
@never_cache
def evolution(request):
    from .evolution import report
    domain_lock()
    data = {'as_of':timezone.localdate().isoformat(),'grouping':'month',**request.GET.dict()}
    form = forms.EvolutionForm(data, company_id=dashboard_company(request.user))
    context = {'form':form}
    if form.is_valid():
        context['analysis'] = report(request.user,**form.cleaned_data)
    return render(request,'reporting/evolution.html',context,status=200 if form.is_valid() else 400)
