"""Conferência fiscal da Agro, sem acionar lançamentos comerciais."""
from django import forms
from django.db import IntegrityError
from apps.inventory.models import StockLocation
from .purchase_services import agro_draft
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.core.services import require
from apps.products.models import Product
from . import bling, services
from .models import InvoiceImport, PurchaseInvoiceImport


class DraftForm(forms.Form):
    location = forms.ModelChoiceField(label='Depósito de destino', queryset=StockLocation.objects.filter(active=True))
    revision = forms.IntegerField(widget=forms.HiddenInput, min_value=1)


def refresh(actor, invoice, purchase):
    if purchase:
        today = timezone.localdate()
        run = bling.sync_page(actor=actor, kind='PURCHASE', start=today, end=today,
                              external_id=invoice.external_id)
        if run.message or run.errors or not run.processed:
            raise ValidationError(run.message or getattr(run, 'issue', '') or 'Confira a pendência na fila.')
        return
    data = bling.read('/nfe/' + invoice.external_id, company_id=invoice.connection.company_id).get('data')
    if not isinstance(data, dict) or str(data.get('id')) != invoice.external_id or str(data.get('tipo')) != '1':
        raise ValidationError('O detalhe não corresponde à nota de saída solicitada.')
    services.stage(actor=actor, connection=invoice.connection, payload=bling.enrich(data))


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def review(request, kind, pk):
    if bling.connection_owner(request.user) != 2:
        raise PermissionDenied
    if kind not in ('compra', 'venda'):
        raise Http404
    purchase = kind == 'compra'
    require(request.user, 'core.operate_purchases' if purchase else 'core.review_bling')
    model = PurchaseInvoiceImport if purchase else InvoiceImport
    invoice = get_object_or_404(model.objects.select_related('connection', 'connection__company'),
                                pk=pk, connection__company_id=2)
    draft = request.method == 'POST' and request.POST.get('action') == 'draft'
    if draft and not purchase:
        raise PermissionDenied
    form = DraftForm(request.POST if draft else None, initial={'revision': invoice.revision})
    if draft:
        if form.is_valid():
            try:
                order = agro_draft(actor=request.user, invoice_id=pk, **form.cleaned_data)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            except IntegrityError:
                messages.error(request, 'Não foi possível vincular a nota. Confira se já existe uma compra com esse documento e série.')
            else:
                messages.success(request, f'Rascunho #{order.pk} vinculado à Agro.')
            return redirect('bling_agro_review', kind=kind, pk=pk)
    elif request.method == 'POST':
        require(request.user, 'core.fetch_bling')
        try:
            refresh(request.user, invoice, purchase)
        except ValidationError as exc:
            messages.error(request, '; '.join(exc.messages))
        return redirect('bling_agro_review', kind=kind, pk=pk)

    blocked = purchase and invoice.buyer_check == PurchaseInvoiceImport.BuyerCheck.MISMATCH
    source = {} if blocked else invoice.source
    lines = []
    items = source.get('items', [])
    codes = {row['code'] for row in items if row.get('code')}
    if purchase:
        products = {product.sku: product for product in
                    Product.objects.filter(sku__in=codes, active=True, kind='SIMPLE')}
    else:
        products = {code: services.resolve(invoice.connection, {'code': code}) for code in codes}
    for row in items:
        product = products.get(row.get('code'))
        compatible = product and services.compatible_units(product.unit, row['unit'])
        lines.append((row, product, compatible))
    return render(request, 'integrations/agro_review.html', {
        'draft_form': form, 'invoice': invoice, 'purchase': purchase, 'source': source, 'lines': lines,
        'installments': source.get('installments' if purchase else 'commission_installments', []),
        'queue_url': 'bling_purchase_queue' if purchase else 'bling_queue',
    })
