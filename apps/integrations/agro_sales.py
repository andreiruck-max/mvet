"""Preparação comercial da saída, mantida apenas na conferência do Bling."""
from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from apps.core.services import audit, require
from apps.inventory.models import StockLocation
from apps.inventory.services import domain_lock
from apps.sales.models import Sale, SalesChannel, TaxRule
from apps.sales.taxes import calculate_tax, suggested_rule
from . import services
from .normalization import eligibility


def amount(label):
    return forms.DecimalField(label=label, min_value=Decimal(0), max_digits=18,
                              decimal_places=2, localize=True)


class PreparationForm(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput)
    channel = forms.ModelChoiceField(label='Canal da Agro', queryset=SalesChannel.objects.filter(company_id=2, active=True))
    location = forms.ModelChoiceField(label='Depósito de saída', queryset=StockLocation.objects.filter(active=True))
    tax_rule = forms.ModelChoiceField(label='Regra na emissão', queryset=TaxRule.objects.none())
    discount = amount('Desconto (R$)')
    shipping_received = amount('Frete recebido (R$)')
    shipping_paid = amount('Frete pago (R$)')
    fees = amount('Taxas (R$)')
    difal = amount('DIFAL (R$)')

    def __init__(self, invoice, data=None):
        super().__init__(data)
        day = invoice.issued_on
        self.fields['tax_rule'].queryset = TaxRule.objects.filter(
            company_id=2, active=True, starts_on__lte=day).filter(Q(ends_on=None) | Q(ends_on__gte=day))
        self.saved = invoice.review_overrides.get('agro_sale', {})
        self.stale = bool(self.saved and self.saved['fingerprint'] != invoice.fingerprint)
        self.initial = dict(revision=invoice.revision, tax_rule=suggested_rule(day, company_id=2),
                            discount=Decimal(invoice.source.get('discount', '0')),
                            shipping_received=Decimal(invoice.source['freight']))
        if self.saved and not self.stale:
            for key, value in self.saved['fields'].items():
                self.initial[key] = Decimal(value) if isinstance(self.fields[key], forms.DecimalField) else value


@transaction.atomic
def prepare(*, actor, invoice_id, data):
    for permission in ('core.review_bling', 'core.operate_sales', 'core.approve_bling'):
        require(actor, permission)
    domain_lock()
    invoice = services._lock_sale_review(actor, invoice_id, 2)
    if (invoice.sale_id or invoice.status != 'PENDING' or invoice.error or invoice.discrepancy
            or not invoice.issued_on or invoice.access_key[6:20] != invoice.connection.issuer):
        raise ValidationError('A nota não está disponível para preparação. Reabra a conferência.')
    form = PreparationForm(invoice, data)
    if not form.is_valid():
        return form
    values = form.cleaned_data
    if values['revision'] != invoice.revision:
        raise ValidationError('A nota mudou. Reabra a conferência antes de salvar.')
    eligibility(invoice.source, purpose_reviewed=True)
    gross = Decimal(0)
    products = []
    for row in invoice.source['items']:
        product = services.resolve(invoice.connection, row)
        if not product or not services.compatible_units(product.unit, row['unit']):
            raise ValidationError(f"Confira o vínculo e a unidade do código {row['code']}.")
        products.append(product.pk)
        gross += Decimal(row['quantity']) * Decimal(row['price'])
    gross = gross.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
    if values['discount'] > gross or gross >= 10**16:
        raise ValidationError('Confira o total dos produtos e o desconto.')
    sale = Sale(company_id=2, date=invoice.issued_on, products_amount=gross,
                **{k: v for k, v in values.items() if k != 'revision'})
    tax, terms = calculate_tax(sale)
    saved = {
        'fields': {k: getattr(v, 'pk', str(v)) for k, v in values.items() if k != 'revision'},
        'fingerprint': invoice.fingerprint, 'products': products, 'gross': str(gross),
        'revenue': str(sale.revenue), 'tax': str(tax), 'terms': terms,
        'difference': str(sale.revenue - Decimal(invoice.source['total'])),
    }
    invoice.review_overrides = {**invoice.review_overrides, 'agro_sale': saved}
    invoice.revision += 1
    invoice.save()
    audit(actor, invoice, 'bling_prepare_agro_sale', form.saved, saved)
    return None
