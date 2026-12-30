"""Explicit single-title collection for confirmed Agro sales."""
from datetime import date
from django.urls import reverse
from django.core import signing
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
from . import services, installments, rescheduling, receipt_batch
from .forms import DateInput, ReverseForm, SettlementForm
from .models import FinancialAccount, FinancialTitle, FinancialOperation, ReceiptReschedule


class CollectionFilter(forms.Form):
    shift = forms.ChoiceField(label='Prazo em relação ao contrato', required=False, choices=[
        ('', 'Todos'), ('changed', 'Alterado'), ('extended', 'Prorrogado'), ('earlier', 'Antecipado')])
    start = forms.DateField(label='Vencimento de', required=False, widget=DateInput())
    end = forms.DateField(label='Até', required=False, widget=DateInput())
    bucket = forms.ChoiceField(label='Situação', required=False, choices=[
        ('', 'Todas em aberto'), ('late','Vencidas'), ('today','Vencem hoje'), ('future','A vencer')])

    def clean(self):
        data = super().clean()
        if data.get('start') and data.get('end') and data['start'] > data['end']:
            raise forms.ValidationError('Confira a ordem das datas.')
        return data


def collections(request, rows, q):
    today = timezone.localdate()
    form = CollectionFilter(request.GET)
    lines = []
    totals = dict.fromkeys(('late', 'today', 'future'), Decimal(0))
    if form.is_valid():
        data = form.cleaned_data
        rows = rows.filter(status='OPEN', settled__lt=F('amount')-F('returned_total')).annotate(
            forecast_amount=F('amount')-F('settled')-F('returned_total'))
        for line in installments.expand(rows, data.get('end')):
            if data['start'] and line.due_date < data['start']:
                continue
            if data['shift'] == 'changed' and line.due_date == line.original_due:
                continue
            line.shift_days = (line.due_date - line.original_due).days
            if (data['shift'] == 'extended' and line.shift_days <= 0
                    or data['shift'] == 'earlier' and line.shift_days >= 0):
                continue
            line.days_late = (today - line.due_date).days
            line.bucket = 'late' if line.days_late > 0 else 'today' if not line.days_late else 'future'
            if data['bucket'] and line.bucket != data['bucket']:
                continue
            totals[line.bucket] += line.forecast_amount
            lines.append(line)
        lines.sort(key=lambda line:(line.due_date, line.pk))
    fmt = request.GET.get('export')
    if fmt in ('xlsx', 'pdf') and form.is_valid():
        return export_collections(request, lines, totals, fmt)
    page = Paginator(lines,40).get_page(request.GET.get('page'))
    batch_form = None
    if lines and allowed(request.user, 'operate_finance', 'receive_titles'):
        batch_form = BatchForm()
        for line in page:
            line.cents = int(line.forecast_amount * 100)
            line.selection = receipt_batch.selection(request.user, line)
    return render(request, 'finance/collections.html', {
        'form':form, 'q':q, 'totals':totals, 'total':sum(totals.values()),
        'page':page, 'batch_form':batch_form})


class ExtraTerm(forms.Form):
    due = forms.DateField(label='Vencimento', widget=DateInput())
    amount = forms.DecimalField(label='Valor (R$)', max_digits=14, decimal_places=2, min_value=Decimal('0.01'))


Terms = forms.formset_factory(ExtraTerm, extra=0, max_num=59, validate_max=True, absolute_max=59)


class Registration(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput)
    due_date = forms.DateField(label='Primeiro vencimento', widget=DateInput())


def allowed(user, *codes):
    return all(has_company_permission(user, 2, 'core.' + code) for code in codes)


def titles():
    return with_totals(FinancialTitle.objects.filter(company_id=2, direction='RECEIVE', source='sale',
                       sale__company_id=2).select_related('sale')).order_by('due_date', 'pk')


def with_totals(rows):
    received = FinancialOperation.objects.filter(title=OuterRef('pk'), kind='SETTLEMENT',
        reversal=None, date__lte=timezone.localdate()).values('title').annotate(
        total=Sum(Greatest(F('principal') - F('discount'), Decimal(0)))).values('total')
    refunds = FinancialOperation.objects.filter(credit_title=OuterRef('pk'), reversal=None).values(
        'credit_title').annotate(total=Sum('actual')).values('total')
    return rows.annotate(
        received_total=Coalesce(Subquery(received), Decimal(0)),
        refund_total=Coalesce(Subquery(refunds), Decimal(0)),
        returned_total=Coalesce(Sum('partial_returns__amount', filter=Q(partial_returns__operation__reversal=None)), Decimal(0)))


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
        if mode == 'due':
            return collections(request, rows, q)
        if mode == 'open':
            rows = rows.filter(status='OPEN', settled__lt=F('amount')-F('returned_total'))
            total = rows.aggregate(value=Sum(F('amount') - F('settled') - F('returned_total')))['value'] or 0
        elif mode == 'credit':
            rows = rows.filter(status='OPEN', received_total__gt=F('refund_total'), settled__gt=F('amount')-F('returned_total')+F('refund_total'))
        elif mode != 'all':
            raise Http404
    if mode != 'new':
        rows = installments.with_receipts(rows)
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
        posted = any(key.startswith('terms-') for key in request.POST)
        terms = Terms(request.POST if posted else None, prefix='terms')
        if (request.method == 'POST' and request.POST.get('action') == 'register'
                and form.is_valid() and (not posted or terms.is_valid())):
            try:
                extras = [(row['due'], row['amount']) for row in terms.cleaned_data if row] if posted else []
                services.register_agro_receivable(actor=request.user, sale_id=pk, extras=extras, **form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                return redirect('agro_receivable', pk=pk)
        return render(request, 'finance/receivable.html', {'form': form, 'sale': sale, 'terms':terms,
            'amount': sale.products_amount - sale.discount + sale.shipping_received})
    form = SettlementForm(request.POST or None, initial={
        'principal': title.remaining, 'actual': title.remaining, 'revision': title.revision})
    form.fields['account'].queryset = FinancialAccount.objects.filter(company_id=2, active=True)
    parts = installments.breakdown(title)
    if parts:
        first = next((p for p in parts if p['balance']), parts[0])
        selected = request.GET.get('parcela')
        first = next((p for p in parts if p['balance'] and str(p['number']) == selected), first)
        form.fields['receipt_number'] = forms.TypedChoiceField(label='Parcela', coerce=int,
            choices=[(p['number'], f"{p['number']} · {p['due']:%d/%m/%Y} · saldo R$ {p['balance']:.2f}".replace('.', ','))
                     for p in parts])
        form.initial.update(receipt_number=first['number'], principal=first['balance'], actual=first['balance'])
        form.order_fields(['receipt_number', 'account', 'date'])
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
        'history':title.reschedules.select_related('actor'),
        'refund_key': uuid4(), 'refunds': title.refunds.select_related('reversal'),
        'can_refund': allowed(request.user, 'operate_finance', 'pay_titles'),
        'title': title, 'parts':parts, 'form': form, 'can_receive': can_receive,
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


def export_collections(request, lines, totals, fmt):
    from apps.core.models import Company
    from apps.core.services import audit
    from apps.reporting.datasets import Dataset
    from apps.reporting.files import pdf, xlsx
    require_agro_configuration(request.user, 'core.view_finance', 'core.export_finance')
    limit = 2000 if fmt == 'pdf' else 10000
    if len(lines) > limit:
        return HttpResponse(f'Limite de {limit} parcelas. Reduza o período para exportar.', status=400)
    company = Company.objects.get(pk=2)
    dataset = Dataset('Agenda de cobrança da Agro',
        ['Vencimento', 'Original', 'Variação (dias)', 'Cliente', 'Venda e parcela', 'Atraso (dias)', 'Saldo (R$)'],
        [[line.due_date, line.original_due, line.shift_days, line.counterparty or '—',
          line.description, max(line.days_late, 0),
          line.forecast_amount] for line in lines],
        notes=f'Saldos pendentes em {timezone.localdate():%d/%m/%Y}. Variação positiva indica prorrogação e negativa indica antecipação. Atraso calculado pelo vencimento atual.',
        totals={'Vencidas':totals['late'], 'Vencem hoje':totals['today'],
                'A vencer':totals['future'], 'Total em aberto':sum(totals.values())})
    content = (xlsx if fmt == 'xlsx' else pdf)(dataset, company.trade_name or company.name)
    audit(request.user, company, 'export_report', after={
        'report':'agro_collections', 'format':fmt, 'rows':len(lines), 'filters':dict(request.GET.lists())})
    response = HttpResponse(content, content_type='application/pdf' if fmt == 'pdf' else
                            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="agro-cobrancas-{timezone.localdate()}.{fmt}"'
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


class ScheduleForm(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput)
    reason = forms.CharField(label='Motivo do acordo', max_length=300)

    def __init__(self, title, data=None):
        super().__init__(data, initial={'revision':title.revision})
        self.rows = rescheduling.terms(title)
        for row in self.rows:
            key = f"due_{row['number']}"
            self.fields[key] = forms.DateField(widget=DateInput(), initial=row['due'],
                                               disabled=not row['balance'], label=f"Parcela {row['number']}")
            row['field'] = self[key]


@login_required
@require_http_methods(['GET','POST'])
def reschedule(request, pk):
    rescheduling.authorize(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    title = get_object_or_404(titles(), sale_id=pk, status='OPEN')
    confirming = request.POST.get('action') == 'confirm'
    form = ScheduleForm(title, None if confirming or request.method == 'GET' else request.POST)
    context = {'title':title, 'form':form}
    try:
        if confirming:
            rescheduling.confirm(request.user, pk, request.POST.get('token',''))
            messages.success(request, 'Vencimentos renegociados.')
            return redirect('agro_receivable', pk=pk)
        if form.is_valid():
            data = form.cleaned_data
            dates = [data[row['field'].name] for row in form.rows]
            plan = rescheduling.proposal(request.user, title, data['revision'], dates, data['reason'])
            context.update(token=signing.dumps(plan, salt=rescheduling.SALT), preview=ReceiptReschedule(**plan))
    except ValidationError as exc:
        if confirming:
            messages.error(request, ' '.join(exc.messages))
            return redirect('agro_receivable', pk=pk)
        form.add_error(None, exc)
    return render(request, 'finance/reschedule.html', context)


class BatchForm(forms.Form):
    account = forms.ModelChoiceField(label='Conta de recebimento',
        queryset=FinancialAccount.objects.filter(company_id=2, active=True))
    date = forms.DateField(label='Data da baixa', initial=timezone.localdate, widget=DateInput())


@login_required
@require_POST
def batch(request):
    receipt_batch.authorize(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    query = request.GET.copy()
    for key in list(query):
        if key not in ('page','q',*CollectionFilter.base_fields):
            del query[key]
    query['mode'] = 'due'
    agenda = reverse('agro_receivables') + '?' + query.urlencode()
    try:
        if request.POST.get('action') == 'confirm':
            count = receipt_batch.confirm(request.user, request.POST.get('token', ''))
            messages.success(request, f'Baixas registradas no lote: {count}.')
            return redirect(agenda)
        form = BatchForm(request.POST)
        if not form.is_valid():
            raise ValidationError('Confira a conta e a data da baixa.')
        account = form.cleaned_data['account']
        day = form.cleaned_data['date']
        token, rows = receipt_batch.preview(request.user, request.POST.getlist('item'), account, day)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
        return redirect(agenda)
    for row in rows:
        row['due'] = date.fromisoformat(row['due'])
        row['amount'] = Decimal(row['amount'])
    return render(request, 'finance/receipt_batch.html', {
        'agenda':agenda, 'token':token, 'rows':rows, 'account':account, 'day':day, 'future':day > timezone.localdate(),
        'total':sum(row['amount'] for row in rows)})
