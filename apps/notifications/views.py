from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import JsonResponse, HttpResponseBadRequest
from django.shortcuts import render, redirect
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from apps.core.services import require
from . import services
from .forms import AgroConfigurationForm, ConfigurationForm, PreferencesForm, ReadForm
from .models import NotificationPreference, KINDS, BackupEvidence
from .selectors import visible, allowed_kinds, destination, owner, configuration_for


def listing(request):
    query = visible(request.user)
    state = request.GET.get('state', 'active')
    if state != 'all':
        query = query.filter(active=state != 'resolved')
    if request.GET.get('read') in ('yes', 'no'):
        query = query.filter(is_read=request.GET['read'] == 'yes')
    if request.GET.get('kind'):
        query = query.filter(kind=request.GET['kind'])
    if request.GET.get('severity'):
        query = query.filter(severity=request.GET['severity'])
    page = Paginator(query, 30).get_page(request.GET.get('page'))
    due_ids = [obj.entity_id for obj in page if obj.company_id == 2 and obj.kind == 'DUE']
    titles = {}
    if due_ids:
        from apps.finance.models import FinancialTitle
        titles = FinancialTitle.objects.filter(company_id=2).only('direction', 'sale_id', 'source').in_bulk(due_ids)
    individual_sale = request.user.has_perm('core.view_sales')
    sales = {}
    if not individual_sale:
        from apps.sales.models import Sale
        ids = [n.entity_id for n in page if n.company_id == 2 and n.kind == 'MARGIN']
        sales = Sale.objects.filter(company_id=2).only('date', 'invoice_number').in_bulk(ids)
    for obj in page:
        obj.destination = destination(obj, titles, individual_sale=individual_sale, sales=sales,
                                      scoped=hasattr(request.user, '_mvet_company_scope'))
    return page


@login_required
@require_GET
def index(request):
    params = request.GET.copy()
    params.pop('page', None)
    config = configuration_for(owner(request.user))
    return render(request, 'notifications/index.html', {
        'page': listing(request), 'query': params.urlencode(), 'config': config,
        'kinds': [(k, label) for k, label in KINDS if k in allowed_kinds(request.user)],
    })


@login_required
@require_GET
def api(request):
    page = listing(request)
    return JsonResponse({'company_id': owner(request.user), 'count': page.paginator.count, 'page': page.number,
        'pages': page.paginator.num_pages, 'results': [dict(id=n.pk, company_id=n.company_id, title=n.title,
            description=n.description, severity=n.severity, kind=n.kind, active=n.active,
            read=n.is_read, revision=n.revision, updated_at=n.updated_at.isoformat(),
            url=n.destination) for n in page]})


@login_required
@require_POST
def read(request, pk):
    form = ReadForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest('Revisão inválida.')
    services.mark_read(actor=request.user, pk=pk, revision=form.cleaned_data['revision'])
    return redirect('notifications')


@login_required
@require_http_methods(['GET', 'POST'])
def preferences(request):
    disabled = NotificationPreference.objects.filter(company_id=owner(request.user), user=request.user, enabled=False).values_list('kind', flat=True)
    form = PreferencesForm(request.POST if request.method == 'POST' else None, user=request.user,
        initial={'enabled': [k for k in allowed_kinds(request.user) if k not in disabled]})
    if request.method == 'POST' and form.is_valid():
        services.preferences(actor=request.user, enabled=form.cleaned_data['enabled'])
        messages.success(request, 'Preferências salvas.')
        return redirect('notifications')
    return render(request, 'notifications/form.html', {'form': form, 'title': 'Minhas preferências de alertas'})


@login_required
@require_http_methods(['GET', 'POST'])
def configuration(request):
    require(request.user, 'core.manage_alerts')
    company_id = owner(request.user)
    config = configuration_for(company_id)
    form_class = AgroConfigurationForm if company_id == 2 else ConfigurationForm
    if company_id == 2 and ('backup' in request.POST or 'backup_hours' in request.POST):
        return HttpResponseBadRequest('Configuração indisponível nesta empresa.')
    form = form_class(request.POST if request.method == 'POST' else None, instance=config)
    if request.method == 'POST' and form.is_valid():
        try:
            services.configure(actor=request.user, data=form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Configuração salva. O próximo processamento aplicará as regras.')
            return redirect('notification_configuration')
    return render(request, 'notifications/form.html', {'form': form, 'title': 'Configuração dos alertas' + (' · MVet Agro' if company_id == 2 else ''),
        'configuration': company_id == 1, 'evidence': BackupEvidence.objects.all()[:10] if company_id == 1 else ()})


@login_required
@require_POST
def refresh(request):
    require(request.user, 'core.manage_alerts')
    services.refresh_selected(actor=request.user)
    messages.success(request, 'Alertas atualizados.')
    return redirect('notifications')
