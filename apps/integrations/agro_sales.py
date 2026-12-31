"""Preparação, confirmação e cancelamento de vendas da Agro via Bling."""
from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from apps.core.services import audit, require
from apps.inventory.models import StockLocation
from apps.inventory.services import domain_lock
from apps.sales import services as sales
from apps.sales.models import Sale, SaleItem, SalesChannel, TaxRule
from apps.sales.tax_access import require_agro_configuration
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
        from apps.commissions.agro_forms import add_choice_fields
        add_choice_fields(self)
        day = invoice.issued_on
        self.fields['tax_rule'].queryset = TaxRule.objects.filter(
            company_id=2, active=True, starts_on__lte=day).filter(Q(ends_on=None) | Q(ends_on__gte=day))
        self.saved = invoice.review_overrides.get('agro_sale', {})
        outdated = self.saved and self.saved['fingerprint'] != invoice.fingerprint
        self.outdated = bool(outdated)
        self.stale = bool(outdated or self.saved.get('review_required'))
        self.initial = dict(revision=invoice.revision, tax_rule=suggested_rule(day, company_id=2),
                            discount=Decimal(invoice.source.get('discount', '0')),
                            shipping_received=Decimal(invoice.source['freight']),
                            shipping_paid=Decimal(invoice.source['freight']), fees=Decimal(0), difal=Decimal(0))
        self.initial.update(services.review_routing(invoice))
        for key in ('location', 'channel'):
            if key in invoice.review_overrides:
                self.initial[key] = invoice.review_overrides[key]
        if self.saved and not outdated:
            for key, value in self.saved['fields'].items():
                self.initial[key] = Decimal(value) if value is not None and isinstance(self.fields[key], forms.DecimalField) else value

        # A batch edit supersedes only the selected fields of an existing preparation.
        if not outdated:
            self.initial.update(self.saved.get('review_required', {}))

    def clean(self):
        from apps.commissions.agro_forms import check_choice
        data = super().clean()
        check_choice(self, data)
        return data


@transaction.atomic
def prepare(*, actor, invoice_id, data, confirm=False):
    if confirm:
        require_agro_configuration(actor, 'core.confirm_sales', 'core.operate_sales',
                                   'core.review_bling', 'core.approve_bling')
    for permission in ('core.review_bling', 'core.operate_sales', 'core.approve_bling'):
        require(actor, permission)
    domain_lock()
    invoice = services._lock_sale_review(actor, invoice_id, 2)
    if confirm and invoice.sale_id:
        raise ValidationError('A nota já possui uma venda vinculada. Confira a situação abaixo.')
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
                **{k: v for k, v in values.items() if k != 'revision' and not k.startswith('agro_')})
    tax, terms = calculate_tax(sale)
    saved = {
        'fields': {k: (v if v is None or isinstance(v, bool) else getattr(v, 'pk', str(v)))
                   for k, v in values.items() if k != 'revision'},
        'fingerprint': invoice.fingerprint, 'products': products, 'gross': str(gross),
        'revenue': str(sale.revenue), 'tax': str(tax), 'terms': terms,
        'difference': str(sale.revenue - Decimal(invoice.source['total'])),
    }
    if confirm:
        old = form.saved
        if not old or form.stale:
            raise ValidationError('Salve a preparação da nota atual antes de confirmar.')
        if any(getattr(values[k], 'pk', values[k]) != form.initial.get(k, False if k == 'agro_fix' else None)
               for k in saved['fields']):
            raise ValidationError('Valores alterados. Salve a preparação antes de confirmar.')
        if (products != old['products'] or gross != Decimal(old['gross'])
                or tax != Decimal(old['tax']) or any(terms[k] != old['terms'][k]
                    for k in ('rule_id', 'rate', 'base_type', 'version_id', 'name'))):
            raise ValidationError('Produtos ou tributação alterados. Salve e confira a preparação novamente.')
        _confirm(actor, invoice, sale, products, values)
        return None
    invoice.review_overrides = {**invoice.review_overrides, 'agro_sale': saved}
    invoice.revision += 1
    invoice.save(update_fields=['review_overrides', 'revision'])
    audit(actor, invoice, 'bling_prepare_agro_sale', form.saved, saved)
    return None


def _confirm(actor, invoice, sale, products, values):
    source = invoice.source
    if (source['key'] != invoice.access_key or source['number'] != invoice.number
            or source['series'] != invoice.series or source['date'] != invoice.issued_on.isoformat()):
        raise ValidationError('A identificação da nota diverge da origem. Atualize a conferência.')
    if sale.channel.commission_payee_id:
        raise ValidationError('O canal requer comissão automática ainda indisponível na Agro.')
    if Sale.objects.filter(company_id=2, invoice_number=invoice.number, invoice_series=invoice.series).exists():
        raise ValidationError('Número e série já utilizados em uma venda da Agro.')
    sale.created_by = actor
    sale.source = 'bling'
    sale.external_id = invoice.external_id
    sale.invoice_number = invoice.number
    sale.invoice_series = invoice.series
    sale.customer_name = source.get('customer_name', '')
    sale.commission_installments = source.get('commission_installments', [])
    sale.creation_fingerprint = invoice.fingerprint
    sale.revision = 1
    sale.full_clean(exclude=['stock_operation', 'return_operation', 'confirmed_by', 'cancelled_by',
                             'confirmed_at', 'cancelled_at', 'tax_snapshot'])
    sale.save()
    for pid, row in zip(products, source['items'], strict=True):
        item = SaleItem(company_id=2, sale=sale, product_id=pid, quantity=Decimal(row['quantity']))
        item.full_clean()
        item.save()
    from apps.commissions.agro_registry import save_choice
    save_choice(sale, actor, values['agro_partner'], values['agro_fixed'])
    sales._post_sale(actor, sale)
    invoice.sale = sale
    invoice.approved_source = source
    invoice.status = 'IMPORTED'
    invoice.revision += 1
    invoice.save(update_fields=['sale', 'approved_source', 'status', 'revision'])
    audit(actor, invoice, 'bling_approve', after={
        'company_id': 2, 'sale': sale.pk, 'fingerprint': invoice.fingerprint,
        'purpose_missing': not bool(source.get('purpose')), 'purpose_reviewed': True,
        'review_action': 'confirm_sale',
    })


@transaction.atomic
def cancel(actor, invoice_id, revision, sale_revision, reason):
    require_agro_configuration(actor, 'core.review_bling', 'core.operate_sales', 'core.cancel_sales')
    domain_lock()
    invoice = services._lock_sale_review(actor, invoice_id, 2)
    sale = Sale.objects.select_for_update().filter(pk=invoice.sale_id, company_id=2, source='bling').first()
    if (not sale or sale.status != 'CONFIRMED' or invoice.revision != revision
            or sale.revision != sale_revision or not reason.strip() or len(reason) > 500):
        raise ValidationError('Confira a situação da venda e informe o motivo do cancelamento.')
    from apps.sales.models import AgroCoverage
    if AgroCoverage.objects.filter(consumption__item__sale=sale, transfer__incoming__reversal__isnull=True).exists():
        raise ValidationError('Estorne a transferência da NF da Mercadovet antes de cancelar esta venda.')
    from apps.sales.supply_postings import require_unposted
    require_unposted(match__origin__consumption__item__sale=sale)
    sales._cancel_sale(actor, sale, reason)
    invoice.revision += 1
    invoice.save(update_fields=['revision'])
