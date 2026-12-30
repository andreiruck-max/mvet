from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from apps.expenses.services import require_owner
from apps.products.models import Product
from . import agro_manual, services, views
from .forms import FilterForm, ReceiveForm, TaxObligationForm
from .models import Purchase
from .selectors import agro_purchases


def check(request, write=False):
    require_owner(request.user, 2)
    if write:
        require_owner(request.user, 2, 'core.operate_purchases')
        if request.method == 'POST' and request.POST.getlist('purchase_company') != ['2']:
            raise PermissionDenied
    else:
        views.check_read(request.user)


@login_required
@never_cache
@require_GET
def listing(request):
    check(request)
    form = FilterForm(request.GET)
    rows = agro_purchases(form.cleaned_data)[0] if form.is_valid() else Purchase.objects.none()
    return render(request, 'purchases/agro_list.html', dict(
        form=form, page=Paginator(rows, 30).get_page(request.GET.get('page'))))


@login_required
@never_cache
@require_GET
def products(request):
    check(request, True)
    term = request.GET.get('q', '').strip()[:120]
    rows = Product.objects.filter(active=True, kind='SIMPLE').filter(
        Q(sku__icontains=term) | Q(name__icontains=term)).order_by('sku')[:25]
    return JsonResponse({'results': [{'id': p.pk, 'label': str(p)} for p in rows] if term else []})


@login_required
@never_cache
@require_http_methods(['GET','POST'])
def edit(request, pk=None):
    check(request, True)
    return views._edit(request, pk, 2)


@login_required
@never_cache
@require_GET
def detail(request, pk):
    check(request)
    order = get_object_or_404(Purchase, pk=pk, company_id=2)
    return show_detail(request, order)


def show_detail(request, order, form=None):
    return render(request, 'purchases/agro_detail.html', dict(
        tax_form=form if form is not None else TaxObligationForm(company_id=2),
        taxes=order.tax_obligations.filter(company_id=2, title__company_id=2).select_related('title'),
        p=order, items=order.items.filter(company_id=2).select_related('category','expense_override__category'),
        terms=order.installments.filter(company_id=2).select_related('financial_title'),
        stock=order.items.filter(moves_stock=True).exists(),
        receive=ReceiveForm(initial={'revision':order.revision})))


@login_required
@never_cache
@require_POST
def tax(request, pk):
    check(request, True)
    require_owner(request.user, 2, 'core.view_finance', 'core.operate_finance', 'core.create_financial_titles')
    order = get_object_or_404(Purchase, company_id=2, pk=pk)
    form = TaxObligationForm(request.POST, company_id=2)
    if form.is_valid():
        try:
            if request.POST.getlist('revision') != [str(order.revision)]:
                raise ValidationError('Reabra a compra atualizada.')
            title = services.create_tax_obligation(actor=request.user, purchase_id=pk, company_id=2,
                revision=order.revision, **form.cleaned_data)
            return redirect('agro_payment', pk=title.pk)
        except ValidationError as exc:
            form.add_error(None, ' '.join(exc.messages))
    return show_detail(request, order, form)


@login_required
@require_POST
def action(request, pk):
    check(request, True)
    action = request.POST.get('action')
    try:
        try:
            revision = int(request.POST.get('revision',''))
        except ValueError:
            raise ValidationError('Reabra a compra para conferir a versão.')
        date = None
        if action in ('direct','receive'):
            form = ReceiveForm(request.POST)
            if not form.is_valid():
                raise ValidationError('Confira a data de recebimento.')
            date = form.cleaned_data['date']
        agro_manual.transition(request.user, pk, action, revision, date, request.POST.get('reason',''))
        messages.success(request, 'Compra atualizada.')
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    return redirect('agro_purchase_detail', pk=pk)
