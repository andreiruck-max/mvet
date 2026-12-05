from decimal import Decimal
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.core.models import Company
from .supply_matches import confirm_match, match_token, release_match
from .models import Sale, SaleSupplyAllocation
from .selectors import sale_shortfalls
from .supply import allocate_supply, allocation_owner, reverse_supply, suppliers_for
from .supply_invoices import can_review_costs, origin_for_review, preview_invoice


class SupplyForm(forms.Form):
    movement = forms.TypedChoiceField(label='Saída da venda', coerce=int)
    supplier = forms.ModelChoiceField(queryset=Company.objects.none(), label='Empresa fornecedora')
    quantity = forms.DecimalField(label='Quantidade da fornecedora', max_digits=18, decimal_places=4, min_value=Decimal('0.0001'))
    reference = forms.CharField(label='Documento ou referência de origem', max_length=180)
    key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)


class ReversalForm(forms.Form):
    key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    reason = forms.CharField(label='Motivo do estorno', max_length=180)


class SupplyInvoiceForm(forms.Form):
    access_key = forms.RegexField(label='Chave da NF-e', regex=r'^[0-9]{44}$', max_length=44, min_length=44)
    position = forms.IntegerField(label='Posição do item na conferência', min_value=1, max_value=100)
    quantity = forms.DecimalField(label='Quantidade a conferir', min_value=Decimal('0.0001'), max_digits=18, decimal_places=4)


@login_required
@require_http_methods(['GET', 'POST'])
def sale_supply(request, pk):
    owner = allocation_owner(request.user)
    sale = get_object_or_404(Sale, pk=pk, company_id=owner)
    suppliers = suppliers_for(request.user, owner)
    history = SaleSupplyAllocation.objects.filter(consumption__item__sale=sale, consumption__company_id=owner)
    totals = dict(history.values('movement_id').annotate(total=Sum('quantity')).values_list('movement_id', 'total'))
    rows = sale_shortfalls(sale, actor=request.user)
    for row in rows:
        row['allocated'] = totals.get(row['movement_id'], 0)
        row['available'] = row['shortfall'] - row['allocated']
    submitted = request.method == 'POST'
    form = SupplyForm(request.POST if submitted else None)
    # Keep completed rows selectable on a POST so a transport retry can reach the idempotent service.
    form.fields['movement'].choices = [
        (r['movement_id'], f"Item #{r['item_id']} · {r['sku']} · {r['location']}") for r in rows
        if r['item_id'] and (r['available'] > 0 or submitted)
    ]
    form.fields['supplier'].queryset = suppliers
    if submitted and form.is_valid():
        data = form.cleaned_data
        try:
            allocate_supply(actor=request.user, sale_id=sale.pk, movement_id=data['movement'],
                            supplier_id=data['supplier'].pk, quantity=data['quantity'], reference=data['reference'], key=data['key'])
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, 'Origem registrada.')
            return redirect('sale_supply', pk=pk)
    entries = list(history.prefetch_related('invoice_matches__release').filter(supplier__in=suppliers, reversal_of__isnull=True)
                   .select_related('supplier', 'actor', 'movement__location', 'movement__product', 'reversal__actor').order_by('pk'))
    for entry in entries:
        entry.document_remaining = entry.quantity - sum(
            match.quantity for match in entry.invoice_matches.all() if not hasattr(match, 'release')
        )
        entry.current_issue = sale.status == 'CONFIRMED' and entry.movement.operation_id == sale.stock_operation_id
        entry.reversal_form = ReversalForm(auto_id=f'id_reversal_{entry.pk}_%s')
    return render(request, 'sales/supply.html', {'sale': sale, 'rows': rows, 'entries': entries, 'form': form,
                  'can_review_costs': can_review_costs(request.user, owner)})


@login_required
@require_http_methods(['GET', 'POST'])
def sale_supply_invoice(request, pk, allocation_id):
    origin = origin_for_review(request.user, pk, allocation_id)
    form = SupplyInvoiceForm(request.POST if request.method == 'POST' else None,
                             initial={'quantity': origin.quantity - (origin.invoice_matches.filter(release__isnull=True)
                                      .aggregate(total=Sum('quantity'))['total'] or 0), 'position': 1})
    result = None
    token = None
    if request.method == 'POST' and 'match_token' in request.POST:
        try:
            confirm_match(request.user, pk, allocation_id, request.POST['match_token'])
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(request, 'Quantidade vinculada à NF.')
        return redirect('sale_supply', pk=pk)
    if request.method == 'POST' and form.is_valid():
        try:
            result = preview_invoice(actor=request.user, sale_id=pk, allocation_id=allocation_id, **form.cleaned_data)
            token = match_token(request.user, result, form.cleaned_data['access_key'])
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, 'sales/supply_invoice.html', {'origin': origin, 'form': form, 'result': result, 'match_token': token})


@login_required
@require_http_methods(['POST'])
def reverse_sale_supply(request, pk, allocation_id):
    allocation_owner(request.user)
    form = ReversalForm(request.POST)
    if form.is_valid():
        try:
            reverse_supply(actor=request.user, sale_id=pk, allocation_id=allocation_id,
                           reason=form.cleaned_data['reason'], key=form.cleaned_data['key'])
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(request, 'Origem estornada.')
    else:
        messages.error(request, 'Informe o motivo do estorno e reabra a página se o envio for inválido.')
    return redirect('sale_supply', pk=pk)


@login_required
@require_http_methods(['POST'])
def release_supply_invoice(request, pk, match_id):
    try:
        release_match(request.user, pk, match_id, request.POST.get('reason', ''))
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.success(request, 'Vínculo documental estornado.')
    return redirect('sale_supply', pk=pk)


@login_required
@require_http_methods(['POST'])
def settle_supply(request, pk, match_id):
    from .supply_postings import settle
    try:
        action = request.POST.get('action')
        if action not in ('settle', 'reverse'):
            raise ValidationError('Ação de regularização inválida.')
        settle(request.user, pk, match_id, reverse=action == 'reverse', reason=request.POST.get('reason', ''))
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.success(request, 'Regularização registrada.' if action == 'settle' else 'Regularização estornada.')
    return redirect('sale_supply', pk=pk)


@login_required
@require_http_methods(['POST'])
def book_supply_payables(request, pk, match_id):
    from .supply_postings import book_invoice_payables
    try:
        book_invoice_payables(request.user, pk, match_id)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.success(request, 'Parcelas da NF registradas no contas a pagar da compradora.')
    return redirect('sale_supply', pk=pk)
