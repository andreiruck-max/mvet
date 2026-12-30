"""Conferência fiscal e compras externas da Agro."""
from django import forms
from django.db import IntegrityError
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.core.services import require
from apps.finance.models import FinancialAccount
from apps.inventory.models import StockLocation
from apps.products.models import Product
from apps.purchases.forms import Installments, ncm_field
from .purchase_services import (agro_draft, edit_agro_draft, confirm_agro_draft,
                                receive_agro_purchase, cancel_agro_purchase, bonus_lines)
from . import agro_sales, bling, services
from .models import InvoiceImport, PurchaseInvoiceImport
from .forms import AliasForm, DecisionForm


class DraftForm(forms.Form):
    st_by_ncm = ncm_field('ICMS-ST')
    difal_by_ncm = ncm_field('DIFAL')
    location = forms.ModelChoiceField(label='Depósito de destino', queryset=StockLocation.objects.filter(active=True))
    revision = forms.IntegerField(widget=forms.HiddenInput, min_value=1)


def expense_choices(post, invoice):
    result = {}
    for index, row in enumerate(invoice.source.get('items', [])):
        raw = post.get(f'category_{index}')
        if not raw:
            continue
        category = forms.IntegerField(min_value=1, max_value=2**63-1).clean(raw)
        competence = forms.DateField(required=False).clean(post.get(f'competence_{index}'))
        result[index] = (category, competence or invoice.issued_on)
    return result


class ConfirmForm(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput, min_value=1)
    purchase_revision = forms.IntegerField(widget=forms.HiddenInput, min_value=1)


class CancelForm(ConfirmForm):
    reason = forms.CharField(label='Motivo do cancelamento', max_length=500,
                             widget=forms.Textarea(attrs={'rows': 2}))


class ReceiptForm(ConfirmForm):
    date = forms.DateField(label='Data do recebimento', initial=timezone.localdate,
                           widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))


class DraftEditForm(DraftForm):
    purchase_revision = forms.IntegerField(widget=forms.HiddenInput, min_value=1)
    account = forms.ModelChoiceField(label='Conta prevista da Agro', required=False,
                                    queryset=FinancialAccount.objects.filter(company_id=2, active=True))
    external_freight = forms.DecimalField(label='Frete fora da NF (R$)', min_value=0,
                                          max_digits=18, decimal_places=2)
    notes = forms.CharField(label='Observações', required=False, max_length=3000,
                            widget=forms.Textarea(attrs={'rows': 2}))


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
    action = request.POST.get('action')
    if request.method == 'POST' and purchase and action in ('reject', 'reopen'):
        from .purchase_services import set_rejected
        decision = DecisionForm(request.POST)
        if decision.is_valid():
            try:
                set_rejected(actor=request.user, company_id=2, invoice_id=pk, rejected=action == 'reject',
                             **decision.cleaned_data)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                messages.success(request, 'Nota rejeitada.' if action == 'reject' else 'Nota reaberta.')
        else:
            messages.error(request, 'Confira o motivo e a versão da nota.')
        return redirect('bling_agro_review', kind=kind, pk=pk)
    preparing = request.method == 'POST' and action in ('prepare_sale', 'confirm_sale')
    if request.method == 'POST' and action == 'cancel_sale':
        if purchase:
            raise PermissionDenied
        try:
            agro_sales.cancel(request.user, pk, forms.IntegerField(min_value=1).clean(request.POST.get('revision')),
                              forms.IntegerField(min_value=1).clean(request.POST.get('sale_revision')),
                              request.POST.get('reason', ''))
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(request, 'Venda cancelada na Agro e estoque devolvido. NF-e preservada no Bling.')
        return redirect('bling_agro_review', kind=kind, pk=pk)
    preparation = None
    if preparing:
        if purchase:
            raise PermissionDenied
        try:
            preparation = agro_sales.prepare(actor=request.user, invoice_id=pk, data=request.POST,
                                               confirm=action == 'confirm_sale')
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            return redirect('bling_agro_review', kind=kind, pk=pk)
        except IntegrityError:
            messages.error(request, 'Falha de integridade. Confira vínculos, número e série da nota.')
            return redirect('bling_agro_review', kind=kind, pk=pk)
        if preparation is None:
            messages.success(request, 'Venda confirmada e estoque baixado na Agro.' if action == 'confirm_sale'
                             else 'Preparação salva na Agro. A nota continua pendente.')
            return redirect('bling_agro_review', kind=kind, pk=pk)
    if request.method == 'POST' and action in ('alias', 'ignore', 'reopen'):
        if purchase:
            raise PermissionDenied
        require(request.user, 'core.map_bling_products' if action == 'alias' else 'core.approve_bling')
        form = AliasForm(request.POST, invoice=invoice) if action == 'alias' else DecisionForm(request.POST)
        if not form.is_valid():
            messages.error(request, 'Confira os dados e a versão da nota.')
        else:
            try:
                if action == 'alias':
                    services.map_product(actor=request.user, invoice_id=pk, company_id=2, **form.cleaned_data)
                    messages.success(request, 'Código vinculado na conexão da Agro.')
                else:
                    services.set_ignored(actor=request.user, invoice_id=pk, company_id=2,
                                         ignored=action == 'ignore', **form.cleaned_data)
                    messages.success(request, 'Nota ignorada.' if action == 'ignore' else 'Nota reaberta.')
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
        return redirect('bling_agro_review', kind=kind, pk=pk)
    has_stock = not purchase or not invoice.purchase_id or invoice.purchase.items.filter(moves_stock=True).exists()
    has_expenses = purchase and invoice.purchase_id and invoice.purchase.items.filter(moves_stock=False).exists()
    can_classify = request.user.has_perm('core.operate_expenses')
    cancel_form = None
    if request.method == 'POST' and request.POST.get('action') == 'cancel':
        if not purchase:
            raise PermissionDenied
        require(request.user, 'core.cancel_purchases')
        cancel_form = CancelForm(request.POST)
        if cancel_form.is_valid():
            try:
                cancel_agro_purchase(actor=request.user, invoice_id=pk, **cancel_form.cleaned_data)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                messages.success(request, 'Compra cancelada na Agro. A NF-e no Bling permanece inalterada.')
        else:
            messages.error(request, 'Confira a versão da compra e informe o motivo em até 500 caracteres.')
        return redirect('bling_agro_review', kind=kind, pk=pk)
    if (purchase and invoice.purchase_id and invoice.purchase.status in ('ORDERED', 'RECEIVED')
            and (not has_expenses or can_classify) and invoice.buyer_check == 'MATCH' and request.user.has_perm('core.cancel_purchases')):
        cancel_form = CancelForm(initial={'revision': invoice.revision, 'purchase_revision': invoice.purchase.revision})
    receiving = request.method == 'POST' and request.POST.get('action') == 'receive'
    receipt_form = None
    if receiving:
        if not purchase:
            raise PermissionDenied
        require(request.user, 'core.receive_purchases')
        receipt_form = ReceiptForm(request.POST)
        if receipt_form.is_valid():
            try:
                receive_agro_purchase(actor=request.user, invoice_id=pk, **receipt_form.cleaned_data)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                messages.success(request, 'Recebimento registrado no estoque da Agro.')
        else:
            messages.error(request, 'Confira a data e a versão da compra.')
        return redirect('bling_agro_review', kind=kind, pk=pk)
    if (purchase and has_stock and invoice.purchase_id and invoice.purchase.status == 'ORDERED'
            and request.user.has_perm('core.receive_purchases') and not invoice.discrepancy
            and not invoice.rejected and not invoice.error and invoice.buyer_check == 'MATCH'):
        receipt_form = ReceiptForm(initial={'revision': invoice.revision, 'purchase_revision': invoice.purchase.revision})
    if request.method == 'POST' and request.POST.get('action') == 'confirm':
        if not purchase:
            raise PermissionDenied
        require(request.user, 'core.confirm_purchases')
        confirmation = ConfirmForm(request.POST)
        if not confirmation.is_valid():
            messages.error(request, 'Reabra a nota para conferir a versão do rascunho.')
        else:
            try:
                confirmed = confirm_agro_draft(actor=request.user, invoice_id=pk, **confirmation.cleaned_data)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                messages.success(request, 'Bonificação confirmada na Agro, sem contas a pagar.'
                                 if confirmed.acquisition_kind == 'BONUS' else
                                 'Compra confirmada na Agro. Parcelas lançadas a pagar.')
        return redirect('bling_agro_review', kind=kind, pk=pk)
    draft = request.method == 'POST' and request.POST.get('action') == 'draft'
    editing = request.method == 'POST' and request.POST.get('action') == 'edit'
    editable = (purchase and (not has_expenses or can_classify) and invoice.purchase_id and not invoice.discrepancy and not invoice.error
                and not invoice.rejected and invoice.buyer_check == PurchaseInvoiceImport.BuyerCheck.MATCH
                and invoice.purchase.status == 'DRAFT')
    if (draft and not purchase) or (editing and not editable):
        raise PermissionDenied
    suggestions = invoice.review_overrides if purchase and not invoice.purchase_id else {}
    form = DraftForm(request.POST if draft else None, initial={
        'revision': invoice.revision, 'location': suggestions.get('location')})
    bonus = purchase and invoice.purchase_id and invoice.purchase.acquisition_kind == 'BONUS'
    offer_bonus = purchase and invoice.buyer_check == 'MATCH' and bonus_lines(invoice.source)
    editor = schedule = None
    if editable:
        order = invoice.purchase
        post = request.POST if editing else None
        editor = DraftEditForm(post, initial={
            'location': order.location_id, 'account': order.account_id, 'notes': order.notes,
            'external_freight': order.external_freight, 'revision': invoice.revision,
            'purchase_revision': order.revision})
        if bonus:
            editor.fields.pop('st_by_ncm')
            editor.fields.pop('difal_by_ncm')
            editor.fields.pop('account')
            editor.fields.pop('external_freight')
        else:
            schedule = Installments(post, prefix='installments', initial=list(
                order.installments.order_by('number').values('due_date', 'amount', 'notes')))
    if editing:
        if editor.is_valid() and (bonus or schedule.is_valid()):
            parts = [] if bonus else [(part['due_date'], part['amount'], part['notes'])
                     for part in schedule.cleaned_data if part and not part.get('DELETE')]
            if bonus:
                editor.cleaned_data.update(account=None, external_freight=order.external_freight)
            try:
                edit_agro_draft(actor=request.user, invoice_id=pk, installments=parts, **editor.cleaned_data)
            except ValidationError as exc:
                editor.add_error(None, exc)
            else:
                messages.success(request, 'Rascunho da Agro atualizado.')
                return redirect('bling_agro_review', kind=kind, pk=pk)
    elif draft:
        if form.is_valid():
            try:
                order = agro_draft(actor=request.user, invoice_id=pk, **form.cleaned_data,
                                   bonus=request.POST.get('bonus') == 'yes',
                                   ncms={i:request.POST.get(f'ncm_{i}', '').strip()
                                         for i in range(len(invoice.source.get('items', [])))},
                                   expenses=expense_choices(request.POST, invoice),
                                   selections={i: request.POST[f'sku_{i}'] for i in range(len(invoice.source.get('items', [])))
                                               if request.POST.get(f'sku_{i}')})
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            except IntegrityError:
                messages.error(request, 'Não foi possível vincular a nota. Confira se já existe uma compra com esse documento e série.')
            else:
                messages.success(request, f'Rascunho #{order.pk} vinculado à Agro.')
            return redirect('bling_agro_review', kind=kind, pk=pk)
    elif request.method == 'POST' and not preparing:
        if action not in (None, 'refresh'):
            from django.http import HttpResponseBadRequest
            return HttpResponseBadRequest('Ação inválida para esta fila.')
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
    linked = purchase and invoice.purchase_id and not invoice.discrepancy
    saved = list(invoice.purchase.items.select_related('product','expense_override').order_by('pk')) if linked else []
    categories = []
    if (purchase and not invoice.purchase_id and not offer_bonus and can_classify and invoice.buyer_check == 'MATCH'
            and not invoice.error and not invoice.rejected and not invoice.discrepancy):
        from apps.expenses.models import ChartOfAccount
        categories = list(ChartOfAccount.objects.filter(company_id=2, active=True, postable=True,
                          nature__in=['OPERATING','FINANCIAL','UNCLASSIFIED']).order_by('code'))
    suggested_category = None
    if suggestions.get('item_mode') == 'NONSTOCK' and not offer_bonus:
        suggested_category = next((c for c in categories if c.pk == suggestions.get('category')), None)
    choices = None
    for index, row in enumerate(items):
        product = saved[index].product if index < len(saved) else products.get(row.get('code'))
        compatible = product and services.compatible_units(product.unit, row['unit'])
        options = None
        if (purchase and not invoice.purchase_id and not compatible and invoice.buyer_check == 'MATCH'
                and not invoice.error and not invoice.rejected and not invoice.discrepancy):
            if choices is None:
                choices = list(Product.objects.filter(active=True, kind='SIMPLE').order_by('sku'))
            options = [item for item in choices if services.compatible_units(item.unit, row['unit'])]
        lines.append((row, product, compatible, options, saved[index] if index < len(saved) else None))
    alias_form = decision_form = None
    if not purchase and not invoice.sale_id:
        if request.user.has_perm('core.approve_bling'):
            if (not preparing and request.user.has_perm('core.operate_sales') and invoice.issued_on
                    and invoice.status == 'PENDING' and not invoice.error and not invoice.discrepancy):
                preparation = agro_sales.PreparationForm(invoice)
            decision_form = DecisionForm(initial={'revision':invoice.revision})
        if (invoice.status == 'PENDING' and not invoice.error and not invoice.discrepancy
                and request.user.has_perm('core.map_bling_products')):
            missing = {row['code'] for row in items if row.get('code') and not products.get(row['code'])}
            if missing:
                alias_form = AliasForm(invoice=invoice, initial={'revision':invoice.revision})
                alias_form.fields['code'].choices = [(k,v) for k,v in alias_form.fields['code'].choices if k in missing]
                alias_form.fields['product'].widget = forms.Select(choices=alias_form.fields['product'].choices)
    return render(request, 'integrations/agro_review.html', {
        'has_return': not purchase and invoice.sale_id and invoice.sale.items.filter(partial_returns__isnull=False, partial_returns__operation__reversal=None).exists(),
        'preparation': preparation, 'alias_form': alias_form, 'decision_form': decision_form,
        'suggested_category': suggested_category, 'suggestions': suggestions,
        'categories': categories, 'has_stock': has_stock, 'has_expenses': has_expenses,
        'stock_total': sum(line.allocated_total for line in saved),
        'expense_total': sum(line.nonstock_total for line in saved),
        'bonus': bonus, 'offer_bonus': offer_bonus,
        'cancel_form': cancel_form, 'linked': linked, 'receipt_form': receipt_form, 'editor': editor, 'schedule': schedule, 'draft_form': form, 'invoice': invoice, 'purchase': purchase, 'source': source, 'lines': lines,
        'installments': source.get('installments' if purchase else 'commission_installments', []),
        'queue_url': 'bling_purchase_queue' if purchase else 'bling_queue',
    })
