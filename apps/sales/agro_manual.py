"""Manual sales under the active Agro grant. Imported documents keep their own workflow."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from apps.accounts.company_access import has_company_permission
from apps.inventory.services import domain_lock
from apps.products.models import Product
from . import services, views
from .forms import CancelForm
from .models import Sale
from .tax_access import require_agro_configuration


def manual():
    return Sale.objects.filter(company_id=2, source='manual')


def permissions(actor):
    return {name: has_company_permission(actor, 2, 'core.' + name) for name in (
        'operate_sales', 'confirm_sales', 'cancel_sales', 'view_costs', 'view_margins')}


@login_required
@require_GET
def index(request):
    require_agro_configuration(request.user, 'core.view_sales')
    rows = manual().select_related('channel').order_by('-date', '-pk')
    term = request.GET.get('q', '').strip()[:120]
    if term:
        rows = rows.filter(Q(customer_name__icontains=term) | Q(invoice_number__icontains=term)
                           | Q(items__product__sku__icontains=term)).distinct()
    return render(request, 'sales/agro_manual.html', {
        'page': Paginator(rows, 30).get_page(request.GET.get('page')),
        'q': term, 'access': permissions(request.user)})


@login_required
@require_GET
def products(request):
    require_agro_configuration(request.user, 'core.view_sales', 'core.operate_sales')
    term = request.GET.get('q', '').strip()[:120]
    rows = Product.objects.filter(active=True).filter(
        Q(sku__icontains=term) | Q(name__icontains=term)).order_by('sku')[:25]
    return JsonResponse({'results': [{'id': p.pk, 'label': str(p)} for p in rows] if term else []})


@login_required
@require_http_methods(['GET', 'POST'])
def edit(request, pk=None):
    require_agro_configuration(request.user, 'core.view_sales', 'core.operate_sales')
    return views._check_agro_request(request) or views._edit(request, pk, 2)


@transaction.atomic
def transition(actor, pk, revision, action, reason):
    if action not in ('confirm', 'cancel'):
        raise ValidationError('Ação inválida.')
    require_agro_configuration(actor, 'core.view_sales', 'core.operate_sales', 'core.' + action + '_sales')
    domain_lock()
    sale = get_object_or_404(manual().select_for_update(), pk=pk)
    if sale.revision != revision or sale.status == 'CANCELLED':
        raise ValidationError('A venda mudou. Confira os dados antes de continuar.')
    if action == 'confirm':
        if sale.status != 'DRAFT':
            raise ValidationError('Somente rascunhos podem ser confirmados.')
        return services._post_sale(actor, sale)
    form = CancelForm({'reason': reason})
    if not form.is_valid():
        raise ValidationError('Informe o motivo do cancelamento em até 500 caracteres.')
    services.check_agro_coverage(sale)
    from .supply_postings import require_unposted
    require_unposted(match__origin__consumption__item__sale=sale)
    return services._cancel_sale(actor, sale, form.cleaned_data['reason'])


@login_required
@require_http_methods(['GET', 'POST'])
def detail(request, pk):
    require_agro_configuration(request.user, 'core.view_sales')
    conflict = views._check_agro_request(request)
    if conflict:
        return conflict
    if request.method == 'POST':
        try:
            sale = transition(request.user, pk, int(request.POST.get('revision', '-1')),
                              request.POST.get('action'), request.POST.get('reason', ''))
            messages.success(request, f'Venda {sale.get_status_display().lower()}.')
        except (ValueError, ValidationError) as exc:
            messages.error(request, '; '.join(exc.messages) if isinstance(exc, ValidationError) else 'Revisão inválida.')
        return redirect('agro_manual_detail', pk=pk)
    sale = get_object_or_404(manual().select_related('channel', 'location'), pk=pk)
    from apps.commissions.agro_registry import choice_for
    return render(request, 'sales/agro_detail.html', {
        'choice': choice_for(sale) if sale.status == 'DRAFT' else None,
        'sale': sale, 'items': sale.items.select_related('product').prefetch_related('partial_returns__operation__reversal'),
        'returned': sale.items.filter(partial_returns__isnull=False, partial_returns__operation__reversal=None).exists(), 'access': permissions(request.user),
        'can_collect': has_company_permission(request.user, 2, 'core.view_finance') and (
            hasattr(sale, 'financial_title') or (
                has_company_permission(request.user, 2, 'core.operate_finance')
                and has_company_permission(request.user, 2, 'core.receive_titles')
                and sale.products_amount - sale.discount + sale.shipping_received > 0))})
