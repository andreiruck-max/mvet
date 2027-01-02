"""Read-only views of the Agro ledger. Payments belong to partners, never to inferred invoices."""
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.company_access import has_company_permission
from apps.crm.forms import DateInput
from apps.sales.tax_access import require_agro_configuration
from . import agro
from .agro_forms import LedgerFilter
from .forms import FilterForm
from .models import AgroPartner, AgroPayment, AgroPlan


STATES = {'CANCELLED': 'Cancelada', 'FORECAST': 'Prevista', 'PARTIAL': 'Parcialmente liberada',
          'RELEASED': 'Totalmente liberada'}
RECEIPTS = {'OPEN': 'Não recebida', 'PARTIAL': 'Parcial', 'FULL': 'Integral'}


def scope(request):
    actor = request.user
    if request.GET.get('mine') != '1' and has_company_permission(actor, 2, 'core.manage_commissions'):
        agro.manage(actor)
        return AgroPartner.objects.order_by('name'), True
    require_agro_configuration(actor, 'core.view_own_commissions')
    people = AgroPartner.objects.filter(profile__user=actor, profile__active=True)
    if not people.exists():
        raise Http404
    return people, False


class ReviewFilter(FilterForm):
    payee = forms.ModelChoiceField(label='Comissionado', queryset=AgroPartner.objects.none(), required=False)
    state = forms.ChoiceField(label='Comissão', choices=[('', 'Todas'), *STATES.items()], required=False)
    payment = forms.ChoiceField(label='Posição do parceiro', required=False, choices=[
        ('', 'Todas'), ('PENDING', 'Saldo a pagar'), ('PAID', 'Pago e sem saldo'),
        ('UNPAID', 'Sem pagamento líquido'), ('NEGATIVE', 'Saldo a compensar')])
    order = forms.ChoiceField(label='Ordem', required=False, choices=LedgerFilter.base_fields['order'].choices)
    q = forms.CharField(label='Cliente / NF / venda', max_length=240, required=False)

    def __init__(self, *args, actor, people, manager, **kwargs):
        self.manager = manager
        super().__init__(*args, actor=actor, **kwargs)
        if manager:
            self.fields['payee'].queryset = people
        self.customers = manager and has_company_permission(actor, 2, 'core.view_sales')
        if not self.customers:
            self.fields['q'].label = 'Venda ou NF'

    def can_choose_payee(self, actor):
        return self.manager

    def apply(self, positions):
        data = self.cleaned_data
        received = None
        if data['received_start'] or data['received_end']:
            receipts = agro.realized_receipts().filter(
                title__sale__agro_plan__rule__partner_id__in=positions, principal__gt=0)
            if data['received_start']:
                receipts = receipts.filter(date__gte=data['received_start'])
            if data['received_end']:
                receipts = receipts.filter(date__lte=data['received_end'])
            received = set(receipts.order_by().values_list('title__sale_id', flat=True))
        result = []
        q = data['q'].casefold()
        for position in positions.values():
            balance, paid = position['balance'], position['paid']
            if data.get('payee') and position['person'] != data['payee']:
                continue
            if data['payment'] and not {
                'PENDING': balance > 0, 'NEGATIVE': balance < 0,
                'PAID': balance == 0 and paid > 0, 'UNPAID': paid == 0,
            }[data['payment']]:
                continue
            for row in position['rows']:
                sale = row['sale']
                if self.customers:
                    row['customer'] = row['plan'].assigned_customer or sale.customer_name
                if q and q != str(sale.pk) and q not in sale.reference.casefold() and not (
                        self.customers and q in row['customer'].casefold()):
                    continue
                if (data['start'] and sale.date < data['start']) or (data['end'] and sale.date > data['end']):
                    continue
                if received is not None and sale.pk not in received:
                    continue
                decorate(row)
                if data['state'] and row['state'] != data['state']:
                    continue
                if data['receipt'] and row['receipt'] != data['receipt']:
                    continue
                result.append(row)
        order = data['order']
        result.sort(key=lambda row: (row['sale'].date, row['plan'].pk), reverse=order != 'date')
        if order in ('credit', 'pending'):
            result.sort(key=lambda row: row[order], reverse=True)
        return result


def decorate(row):
    sale = row['sale']
    face = sale.products_amount - sale.discount + sale.shipping_received
    if sale.status != 'CONFIRMED':
        state = 'CANCELLED'
    elif row['current'] and row['credit'] == row['current']:
        state = 'RELEASED'
    else:
        state = 'PARTIAL' if row['credit'] else 'FORECAST'
    receipt = 'OPEN' if not row['principal'] else 'FULL' if row['principal'] >= face else 'PARTIAL'
    row.update(state=state, state_label=STATES[state], receipt=receipt, receipt_label=RECEIPTS[receipt])


@login_required
@never_cache
@require_GET
def index(request):
    people, manager = scope(request)
    form = ReviewFilter(request.GET, actor=request.user, people=people, manager=manager)
    rows, positions = [], {}
    if form.is_valid():
        positions = agro.positions(people, details=True)
        rows = form.apply(positions)
    balances = [state['balance'] for state in positions.values()]
    return render(request, 'commissions/agro_review.html', {
        'form': form, 'manager': manager, 'page': Paginator(rows, 50).get_page(request.GET.get('page')),
        'released': sum(state['released'] for state in positions.values()),
        'paid': sum(state['paid'] for state in positions.values()),
        'due': sum(b for b in balances if b > 0), 'debt': -sum(b for b in balances if b < 0),
    }, status=200 if form.is_valid() else 400)


@login_required
@never_cache
@require_GET
def detail(request, pk):
    people, manager = scope(request)
    if pk > 2**63 - 1:
        raise Http404
    plans = AgroPlan.objects.filter(pk=pk, rule__partner__in=people)
    row = next(agro.plan_rows(plans), None)
    if row is None:
        raise Http404
    decorate(row)
    sale, contract = row['sale'], row['contract']
    terms = agro.effective_terms(sale, contract.terms) if sale.status == 'CONFIRMED' else []
    can_collect = False
    if manager and sale.status == 'CONFIRMED' and all(
            has_company_permission(request.user, 2, 'core.' + code) for code in ('view_finance', 'view_sales')):
        from apps.finance.receivables import titles
        can_collect = titles().filter(sale_id=sale.pk).exists() or (
            sale.products_amount - sale.discount + sale.shipping_received > 0 and all(
                has_company_permission(request.user, 2, 'core.' + code)
                for code in ('operate_finance', 'receive_titles')))
    return render(request, 'commissions/agro_detail.html', {
        'can_collect': can_collect,
        'row': row, 'terms': terms, 'manager': manager,
        'history': row['plan'].revisions.order_by('-revision').only('created_at', 'kind', 'revision'),
    })


class PaymentFilter(forms.Form):
    payee = forms.ModelChoiceField(label='Comissionado', queryset=AgroPartner.objects.none(), required=False)
    start = forms.DateField(label='Registro de', widget=DateInput(), required=False)
    end = forms.DateField(label='Até', widget=DateInput(), required=False)
    kind = forms.ChoiceField(label='Movimento', required=False, choices=[
        ('', 'Todos'), ('payment', 'Pagamentos'), ('reversal', 'Estornos')])

    def __init__(self, *args, people, manager, **kwargs):
        super().__init__(*args, **kwargs)
        if manager:
            self.fields['payee'].queryset = people
        else:
            self.fields.pop('payee')

    def clean(self):
        data = super().clean()
        if data.get('start') and data.get('end') and data['start'] > data['end']:
            raise forms.ValidationError('Confira as datas de registro.')
        return data


@login_required
@never_cache
@require_GET
def payments(request):
    people, manager = scope(request)
    form = PaymentFilter(request.GET, people=people, manager=manager)
    rows = AgroPayment.objects.none()
    if form.is_valid():
        data = form.cleaned_data
        rows = AgroPayment.objects.filter(partner__in=people).select_related('partner', 'reversal')
        if manager:
            rows = rows.select_related('actor', 'title_operation', 'bank_operation')
        if data.get('payee'):
            rows = rows.filter(partner=data['payee'])
        if data['start']:
            rows = rows.filter(created_at__date__gte=data['start'])
        if data['end']:
            rows = rows.filter(created_at__date__lte=data['end'])
        if data['kind']:
            rows = rows.filter(reversal_of__isnull=data['kind'] == 'payment')
    return render(request, 'commissions/agro_payments.html', {
        'form': form, 'manager': manager,
        'page': Paginator(rows.order_by('-created_at', '-pk'), 50).get_page(request.GET.get('page')),
    }, status=200 if form.is_valid() else 400)
