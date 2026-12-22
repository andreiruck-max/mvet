"""Simulação de fornecimento no depósito físico, sem emissão ou reserva."""
from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Q, prefetch_related_objects
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.access import master
from apps.inventory.models import StockBalance, StockLocation
from apps.inventory.services import quant
from apps.sales.models import TaxRule
from apps.sales.taxes import effective_terms
from .agro_coverage import outstanding
from .agro_invoices import require_buyer
from .models import GroupInvoiceProduct

CENT = Decimal('0.01')


class NeedsForm(forms.Form):
    location = forms.ModelChoiceField(label='Depósito', queryset=StockLocation.objects.filter(active=True),
                                      empty_label='Todos os depósitos', required=False)
    q = forms.CharField(label='SKU ou produto', max_length=120, required=False)
    rule = forms.ModelChoiceField(label='Tributação da Mercadovet', queryset=TaxRule.objects.none(),
                                   empty_label='Consultar sem estimar preço', required=False)

    def __init__(self, data, day):
        super().__init__(data)
        self.day = day
        self.rate = None
        self.fields['rule'].queryset = TaxRule.objects.filter(
            company_id=1, company__active=True, active=True, starts_on__lte=day
        ).filter(Q(ends_on=None) | Q(ends_on__gte=day))

    def clean_rule(self):
        rule = self.cleaned_data['rule']
        if rule:
            rate, _, _ = effective_terms(rule, self.day)
            if rate >= 100:
                raise ValidationError('Alíquota de 100% não permite calcular um preço de equilíbrio.')
            self.rate = rate
        return rule


def quote(cost, quantity, rate):
    gross = (cost * 100 / (100 - rate)).quantize(CENT, rounding=ROUND_HALF_UP)
    tax = (gross * rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    return dict(gross=gross, tax=tax, unit=quant(gross / quantity), residual=gross - tax - cost)


def survey(filters, rate):
    debts = StockBalance.objects.filter(company_id=2, quantity__lt=0).select_related('product', 'location')
    if filters['location']:
        debts = debts.filter(location=filters['location'])
    if term := filters['q']:
        debts = debts.filter(Q(product__sku__icontains=term) | Q(product__name__icontains=term))
    debts = list(debts.order_by('location__name', 'product__sku'))
    ids = {b.product_id for b in debts}
    supply = {(b.product_id, b.location_id): b for b in StockBalance.objects.filter(
        company_id=1, company__active=True, product_id__in=ids, quantity__gt=0)}
    pending = {}
    for link in GroupInvoiceProduct.objects.filter(product_id__in=ids, document__transfer__isnull=True,
            document__buyer_id=2, document__supplier_id=1).select_related('document'):
        doc = link.document
        pending.setdefault(link.product_id, set()).add(f"{doc.evidence['number']} / {doc.evidence['series']}")
    rows = []
    total_cost = total_gross = total_tax = Decimal(0)
    for debt in debts:
        stock = supply.get((debt.product_id, debt.location_id))
        available = stock.quantity if stock else Decimal(0)
        shortage = -debt.quantity
        quantity = min(shortage, available)
        row = dict(product=debt.product, location=debt.location, shortage=shortage, available=available,
                   pending=sorted(pending.get(debt.product_id, ())))
        try:
            row['issues'] = list(outstanding(debt.product, debt.location, shortage))
        except ValidationError as exc:
            row['warning'] = ' '.join(exc.messages)
            quantity = Decimal(0)
        if not debt.location.active or not debt.product.active:
            row['warning'] = 'Produto ou depósito inativo.'
            quantity = Decimal(0)
        row.update(quantity=quantity, missing=shortage-quantity)
        if quantity:
            cost = stock.value if quantity == available else min(stock.value, quant(quantity * stock.average_cost))
            row['cost'] = cost
            total_cost += cost
            if rate is not None:
                row.update(quote(cost, quantity, rate))
                total_gross += row['gross']
                total_tax += row['tax']
        rows.append(row)
    sales = [issue.item.sale for row in rows for issue, _ in row.get('issues', ())]
    prefetch_related_objects(sales, 'bling_import')
    return dict(rows=rows, total_cost=total_cost, total_gross=total_gross, total_tax=total_tax,
                residual=total_gross-total_tax-total_cost, rate=rate)


@login_required
@never_cache
@require_GET
def needs(request):
    master(request.user)
    require_buyer(request.user)
    outermost = not connection.in_atomic_block
    with transaction.atomic():
        # Read one consistent stock snapshot without serializing stock writers.
        if outermost and connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        form = NeedsForm(request.GET, timezone.localdate())
        context = dict(form=form)
        if form.is_valid():
            context.update(survey(form.cleaned_data, form.rate))
    return render(request, 'purchases/agro_needs.html', context, status=400 if form.errors else 200)
