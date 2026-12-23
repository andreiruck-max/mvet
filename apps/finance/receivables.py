"""Explicit single-title collection for confirmed Agro sales."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from decimal import Decimal
from django.db.models import F, Q, Sum, OuterRef, Subquery
from uuid import uuid4
from .agro_cash import debit
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.company_access import has_company_permission
from apps.sales.models import Sale
from apps.sales.tax_access import require_agro_configuration
from . import services
from .forms import DateInput, ReverseForm, SettlementForm
from .models import FinancialAccount, FinancialTitle, FinancialOperation


class Registration(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput)
    due_date = forms.DateField(label='Vencimento', widget=DateInput())


def allowed(user, *codes):
    return all(has_company_permission(user, 2, 'core.' + code) for code in codes)


def titles():
    received = FinancialOperation.objects.filter(title=OuterRef('pk'), kind='SETTLEMENT',
        reversal=None, date__lte=timezone.localdate()).values('title').annotate(
        total=Sum(Greatest(F('principal') - F('discount'), Decimal(0)))).values('total')
    refunds = FinancialOperation.objects.filter(credit_title=OuterRef('pk'), reversal=None).values(
        'credit_title').annotate(total=Sum('actual')).values('total')
    return FinancialTitle.objects.filter(company_id=2, direction='RECEIVE', source='sale',
                                         sale__company_id=2).select_related('sale').annotate(
        received_total=Coalesce(Subquery(received), Decimal(0)),
        refund_total=Coalesce(Subquery(refunds), Decimal(0)),
        returned_total=Coalesce(Sum('partial_returns__amount', filter=Q(partial_returns__operation__reversal=None)), Decimal(0))).order_by('due_date', 'pk')


def stale(request):
    if request.method == 'POST' and request.POST.getlist('sales_company') != ['2']:
        return HttpResponse('Confira a empresa e reabra a página.', status=409)


@login_required
@require_GET
def index(request):
    require_agro_configuration(request.user, 'core.view_finance')
    can_register = allowed(request.user, 'view_sales', 'operate_finance', 'receive_titles')
    mode = request.GET.get('mode', 'open')
    q = request.GET.get('q', '').strip()[:120]
    total = None
    if mode == 'new':
        if not can_register:
            raise PermissionDenied
        rows = Sale.objects.filter(company_id=2, status='CONFIRMED', financial_title__isnull=True).annotate(
            collectible=F('products_amount') - F('discount') + F('shipping_received')
        ).filter(collectible__gt=0).order_by('-date', '-pk')
        if q:
            rows = rows.filter(Q(customer_name__icontains=q) | Q(invoice_number__icontains=q))
    else:
        rows = titles()
        if q:
            rows = rows.filter(Q(counterparty__icontains=q) | Q(sale__invoice_number__icontains=q))
        if mode == 'open':
            rows = rows.filter(status='OPEN', settled__lt=F('amount')-F('returned_total'))
            total = rows.aggregate(value=Sum(F('amount') - F('settled') - F('returned_total')))['value'] or 0
        elif mode == 'credit':
            rows = rows.filter(status='OPEN', received_total__gt=F('refund_total'), settled__gt=F('amount')-F('returned_total')+F('refund_total'))
        elif mode != 'all':
            raise Http404
    return render(request, 'finance/receivables.html', {
        'page': Paginator(rows, 40).get_page(request.GET.get('page')), 'total': total,
        'can_register': can_register, 'q': q, 'mode': mode})


@login_required
@require_http_methods(['GET', 'POST'])
def detail(request, pk):
    require_agro_configuration(request.user, 'core.view_finance')
    conflict = stale(request)
    if conflict:
        return conflict
    title = titles().filter(sale_id=pk).first()
    can_receive = allowed(request.user, 'operate_finance', 'receive_titles')
    if not title:
        require_agro_configuration(request.user, 'core.view_sales', 'core.operate_finance', 'core.receive_titles')
        sale = get_object_or_404(Sale, pk=pk, company_id=2, status='CONFIRMED')
        form = Registration(request.POST or None, initial={'revision': sale.revision})
        if request.method == 'POST' and request.POST.get('action') == 'register' and form.is_valid():
            try:
                services.register_agro_receivable(actor=request.user, sale_id=pk, **form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                return redirect('agro_receivable', pk=pk)
        return render(request, 'finance/receivable.html', {'form': form, 'sale': sale,
            'amount': sale.products_amount - sale.discount + sale.shipping_received})
    form = SettlementForm(request.POST or None, initial={
        'principal': title.remaining, 'actual': title.remaining, 'revision': title.revision})
    form.fields['account'].queryset = FinancialAccount.objects.filter(company_id=2, active=True)
    if request.method == 'POST' and request.POST.get('action') in ('refund', 'undo_refund'):
        from uuid import UUID
        try:
            undo_cash = request.POST['action'] == 'undo_refund'
            debit(request.user, UUID(request.POST['key']), request.POST['reason'], title_id=title.pk,
                  revision=int(request.POST['revision']),
                  reverse_id=forms.IntegerField(min_value=1, max_value=2**63-1).clean(request.POST['refund']) if undo_cash else None,
                  amount=None if undo_cash else forms.DecimalField(decimal_places=2, max_digits=14).clean(request.POST['amount']),
                  account_id=None if undo_cash else forms.IntegerField(min_value=1, max_value=2**63-1).clean(request.POST['account']))
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        except (KeyError, ValueError):
            messages.error(request, 'Confira os dados do reembolso.')
        else:
            messages.success(request, 'Estorno registrado.' if undo_cash else 'Reembolso registrado no extrato.')
        return redirect('agro_receivable', pk=pk)
    if request.method == 'POST':
        if not can_receive:
            raise PermissionDenied
        if request.POST.get('action') != 'receive':
            return redirect('agro_receivable', pk=pk)
        if form.is_valid():
            data = form.cleaned_data.copy()
            account = data.pop('account')
            try:
                services.settle(actor=request.user, company_id=2, title_id=title.pk,
                                account_id=account.pk, **data)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                messages.success(request, 'Recebimento registrado.')
                return redirect('agro_receivable', pk=pk)
    return render(request, 'finance/receivable.html', {
        'refund_key': uuid4(), 'refunds': title.refunds.select_related('reversal'),
        'can_refund': allowed(request.user, 'operate_finance', 'pay_titles'),
        'title': title, 'form': form, 'can_receive': can_receive,
        'can_reverse': allowed(request.user, 'operate_finance', 'reverse_finance'),
        'operations': title.operations.select_related('reversal').prefetch_related('entries__account'),
        'reverse_form': ReverseForm()})


@login_required
@require_POST
def undo(request, pk, operation_id):
    require_agro_configuration(request.user, 'core.view_finance', 'core.operate_finance', 'core.reverse_finance')
    conflict = stale(request)
    if conflict:
        return conflict
    title = get_object_or_404(titles(), sale_id=pk)
    op = get_object_or_404(title.operations, pk=operation_id, company_id=2, kind='SETTLEMENT')
    form = ReverseForm(request.POST)
    if form.is_valid():
        try:
            services.reverse(actor=request.user, company_id=2, pk=op.pk, **form.cleaned_data)
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(request, 'Recebimento estornado.')
    else:
        messages.error(request, 'Confira a data e o motivo do estorno.')
    return redirect('agro_receivable', pk=pk)
