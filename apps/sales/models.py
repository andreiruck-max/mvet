import uuid
from decimal import Decimal
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.utils import timezone
from apps.products.models import NamedActive, Product
from apps.inventory.models import StockLocation, StockOperation, StockMovement, Immutable


def money(label):
    return models.DecimalField(label, max_digits=18, decimal_places=2, default=0, validators=[MinValueValidator(0)])

class SalesChannel(NamedActive):
    name = models.CharField('Nome', max_length=120)
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    commission_payee = models.ForeignKey('commissions.Payee', on_delete=models.PROTECT, null=True, blank=True, verbose_name='Comissionado automático', related_name='sales_channels')
    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['company','name'],name='unique_company_sales_channel')]

class TaxRule(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    name = models.CharField('Nome', max_length=120)
    rate = models.DecimalField('Alíquota (%)', max_digits=7, decimal_places=4, validators=[MinValueValidator(0), MaxValueValidator(100)])
    starts_on = models.DateField('Início da vigência')
    ends_on = models.DateField('Fim da vigência', null=True, blank=True)
    base = models.CharField('Base de cálculo', max_length=20, choices=[('REVENUE','Receita operacional, incluindo ajuste gerencial'),('PRODUCTS','Produtos − desconto')])
    active = models.BooleanField('Ativa', default=True)
    class Meta:
        ordering = ['name', '-starts_on']
        constraints = [models.CheckConstraint(condition=models.Q(rate__gte=0,rate__lte=100),name='sales_tax_rate_range'), models.CheckConstraint(condition=models.Q(ends_on__isnull=True)|models.Q(ends_on__gte=models.F('starts_on')),name='sales_tax_dates')]
    def __str__(self): return self.name

class Sale(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    commission_installments = models.JSONField(default=list, blank=True)
    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    creation_fingerprint = models.CharField(max_length=64, editable=False)
    revision = models.PositiveIntegerField(default=0, editable=False)
    date = models.DateField('Data da venda', db_index=True, default=timezone.localdate)
    invoice_number = models.CharField('Número da NF', max_length=40, blank=True, default='')
    invoice_series = models.CharField('Série', max_length=20, blank=True, default='')
    customer_name = models.CharField('Cliente', max_length=240, blank=True)
    commission_payee = models.ForeignKey('commissions.Payee', on_delete=models.PROTECT, null=True, blank=True, verbose_name='Comissionado (opcional)', related_name='assigned_sales')
    commission_manual_total = models.DecimalField('Comissão manual (R$)', max_digits=18, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    channel = models.ForeignKey(SalesChannel, on_delete=models.PROTECT, verbose_name='Canal', null=True, blank=True)
    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT, verbose_name='Local de estoque', null=True, blank=True)
    products_amount = money('Valor dos produtos (R$)')
    discount = money('Desconto (R$)')
    shipping_received = money('Frete recebido (R$)')
    revenue_adjustment = models.DecimalField('Ajuste gerencial da receita (R$)', max_digits=18, decimal_places=2, default=0)
    revenue_adjustment_reason = models.CharField('Motivo do ajuste de receita', max_length=500, blank=True)
    shipping_paid = money('Frete pago (R$)')
    fees = money('Taxas (R$)')
    difal = money('DIFAL (R$)')
    commission = money('Comissão (R$)')
    other_costs = money('Outros custos variáveis (R$)')
    extra_costs_total = money('Total de taxas extras')
    tax_rule = models.ForeignKey(TaxRule, null=True, blank=True, on_delete=models.PROTECT, verbose_name='Regra tributária')
    tax_override = models.DecimalField('Imposto manual (R$)', max_digits=18, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    tax_reason = models.CharField('Motivo do imposto manual', max_length=500, blank=True)
    notes = models.TextField('Observação', blank=True, max_length=3000)
    status = models.CharField(max_length=12, choices=[('DRAFT','Rascunho'),('CONFIRMED','Confirmada'),('CANCELLED','Cancelada')], default='DRAFT', db_index=True)
    tax_snapshot = models.JSONField(default=dict, editable=False)
    tax_amount = money('Imposto aplicado')
    cmv = models.DecimalField(max_digits=24, decimal_places=6, default=0, editable=False)
    cmv_adjustment = models.DecimalField(max_digits=24, decimal_places=6, default=0, editable=False)
    minimum_margin = models.DecimalField(max_digits=6, decimal_places=2, default=0, editable=False)
    stock_operation = models.OneToOneField(StockOperation, null=True, on_delete=models.PROTECT, related_name='sale_confirmation', editable=False)
    return_operation = models.OneToOneField(StockOperation, null=True, on_delete=models.PROTECT, related_name='sale_cancellation', editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='created_sales')
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='confirmed_sales')
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='cancelled_sales')
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, editable=False)
    cancelled_at = models.DateTimeField(null=True, editable=False)
    cancellation_reason = models.CharField(max_length=500, blank=True)
    external_id = models.CharField(max_length=120, blank=True)
    source = models.CharField(max_length=40, default='manual')
    class Meta:
        ordering = ['-date','-pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1) | models.Q(company_id=2, source__in=('bling','manual'), commission_payee__isnull=True, commission_manual_total__isnull=True, commission__gte=0) & (models.Q(commission=0) | models.Q(status__in=('CONFIRMED','CANCELLED'))), name='sale_document_enabled_owner'), models.UniqueConstraint(fields=['company','invoice_number','invoice_series'],condition=~models.Q(invoice_number=''),name='sales_unique_company_invoice'), models.CheckConstraint(condition=models.Q(discount__lte=models.F('products_amount')),name='sales_valid_discount'),
            models.CheckConstraint(condition=models.Q(products_amount__gte=models.F('discount')-models.F('shipping_received')-models.F('revenue_adjustment')), name='sales_nonnegative_revenue'),
            models.CheckConstraint(condition=models.Q(status='DRAFT') | models.Q(status='CANCELLED') | models.Q(channel__isnull=False, location__isnull=False), name='sales_confirmed_context')]
        indexes = [models.Index(fields=['channel','date'])]
    @property
    def revenue(self): return self.products_amount - self.discount + self.shipping_received + self.revenue_adjustment
    @property
    def reference(self): return f'NF {self.invoice_number}' if self.invoice_number else f'Venda #{self.pk} (sem NF)'
    @property
    def effective_cmv(self): return self.cmv + self.cmv_adjustment
    @property
    def contribution(self): return self.revenue-self.effective_cmv-self.shipping_paid-self.fees-self.tax_amount-self.difal-self.commission-self.other_costs-self.extra_costs_total
    @property
    def margin_percent(self): return self.contribution/self.revenue*100 if self.revenue else None
    @property
    def margin_label(self):
        if self.contribution < 0: return 'MARGEM NEGATIVA'
        if self.margin_percent is None: return 'SEM RECEITA'
        return 'ALERTA' if self.margin_percent < self.minimum_margin else 'POSITIVA'

class SaleItem(models.Model):
    @property
    def return_balance(self):
        return self.quantity - sum(r.quantity for r in self.partial_returns.all() if not hasattr(r.operation, "reversal"))

    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=4, validators=[MinValueValidator(Decimal('0.0001'))])
    sku_snapshot = models.CharField(max_length=60, blank=True)
    name_snapshot = models.CharField(max_length=240, blank=True)
    unit_cost = models.DecimalField(max_digits=24, decimal_places=6, default=0)
    cmv = models.DecimalField(max_digits=24, decimal_places=6, default=0)
    class Meta:
        ordering = ['pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id__in=(1, 2)), name='sale_item_enabled_owner'), models.CheckConstraint(condition=models.Q(quantity__gt=0),name='sales_positive_quantity')]

class SaleConsumption(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    item = models.ForeignKey(SaleItem, on_delete=models.PROTECT, related_name='consumptions')
    movement = models.OneToOneField(StockMovement, on_delete=models.PROTECT)


    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id__in=(1, 2)), name='sale_consumption_enabled_owner')]

class SaleMovementOrigin(Immutable):
    """Original sale line for a return, recovery, or replacement issue."""
    movement = models.OneToOneField(StockMovement, on_delete=models.PROTECT, related_name='sale_line_origin')
    operation = models.ForeignKey(StockOperation, on_delete=models.PROTECT)
    consumption = models.ForeignKey(SaleConsumption, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['operation', 'consumption'], name='sale_origin_once_per_operation'),
        ]


class SaleSupplyAllocation(Immutable):
    key = models.UUIDField(unique=True, editable=False)
    movement = models.ForeignKey(StockMovement, on_delete=models.PROTECT, related_name='supply_allocations')
    consumption = models.ForeignKey(SaleConsumption, on_delete=models.PROTECT)
    supplier = models.ForeignKey('core.Company', on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    reference = models.CharField(max_length=180)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    reversal_of = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='reversal')

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(reversal_of__isnull=True, quantity__gt=0) |
                           models.Q(reversal_of__isnull=False, quantity__lt=0)),
                name='sale_supply_allocation_direction'),
        ]


class SaleExtraCost(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='extra_costs')
    name = models.CharField('Taxa / descrição', max_length=120)
    amount = money('Valor (R$)')
    class Meta:
        ordering = ['pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id__in=(1,2)), name='sale_extra_enabled_owner'), models.CheckConstraint(condition=models.Q(amount__gte=0), name='sales_extra_nonnegative')]

class TaxRateChange(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    rule = models.ForeignKey(TaxRule, on_delete=models.PROTECT, related_name='changes')
    effective_from = models.DateField('Usar a partir de')
    rate = models.DecimalField('Nova alíquota (%)', max_digits=7, decimal_places=4, validators=[MinValueValidator(0), MaxValueValidator(100)])
    base = models.CharField('Base de cálculo', max_length=20, choices=TaxRule._meta.get_field('base').choices)
    reason = models.CharField('Motivo', max_length=500)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-effective_from','-pk']
        indexes = [models.Index(fields=['rule','effective_from'])]
        constraints = [models.CheckConstraint(condition=models.Q(rate__gte=0,rate__lte=100),name='sales_changed_tax_rate_range')]

class SaleTaxRevision(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='tax_revisions')
    change = models.ForeignKey(TaxRateChange, on_delete=models.PROTECT, related_name='revisions')
    before_amount = money('Imposto anterior')
    after_amount = money('Imposto recalculado')
    before_snapshot = models.JSONField()
    after_snapshot = models.JSONField()
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id__in=(1, 2)), name='sales_tax_revision_enabled_owner'), models.UniqueConstraint(fields=['sale','change'],name='sales_unique_tax_revision')]


class SaleCorrection(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    key=models.UUIDField(default=uuid.uuid4,unique=True)
    sale=models.ForeignKey(Sale,on_delete=models.PROTECT,related_name='corrections')
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at=models.DateTimeField(auto_now_add=True)
    reason=models.CharField(max_length=500)
    before_revision=models.PositiveIntegerField()
    before=models.JSONField()
    after=models.JSONField()
    @property
    def display_changes(self):
        from django.utils.formats import number_format
        rows = []
        for name, value in self.before.items():
            if name in ('tax_snapshot','channel_name','location_name','stock_operation_id') or value == self.after.get(name): continue
            if name in ('channel_id','location_id'):
                field = name.removesuffix('_id')
                rows.append((Sale._meta.get_field(field).verbose_name, self.before.get(field+'_name',str(value)), self.after.get(field+'_name',str(self.after[name]))))
            else:
                rows.append((Sale._meta.get_field(name).verbose_name, number_format(Decimal(value),2,force_grouping=True), number_format(Decimal(self.after[name]),2,force_grouping=True)))
        before_tax=self.before.get('tax_snapshot',{});after_tax=self.after.get('tax_snapshot',{})
        if before_tax.get('rate')!=after_tax.get('rate'):
            rows.append(('Alíquota (%)',before_tax.get('rate') or 'Valor informado',after_tax.get('rate') or 'Valor informado'))
        if before_tax.get('correction_mode')!=after_tax.get('correction_mode'):
            labels={'rate':'Alíquota exclusiva da venda','amount':'Valor informado'}
            rows.append(('Tratamento do imposto',labels.get(before_tax.get('correction_mode'),'Tratamento anterior'),labels.get(after_tax.get('correction_mode'),'Tratamento anterior')))
        return rows

    class Meta:
        constraints=[models.CheckConstraint(condition=models.Q(company_id__in=(1, 2)), name='sales_correction_enabled_owner'), models.UniqueConstraint(fields=['sale','before_revision'],name='sales_unique_correction_revision')]

class SaleRecovery(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    key = models.UUIDField(default=uuid.uuid4, unique=True)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='recoveries')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=500)
    before_revision = models.PositiveIntegerField()
    before_fees = money('Taxas anteriores')
    after_fees = money('Taxas corrigidas')
    cancellation_snapshot = models.JSONField()
    original_operation = models.ForeignKey(StockOperation, on_delete=models.PROTECT, related_name='+')
    returned_operation = models.OneToOneField(StockOperation, on_delete=models.PROTECT, related_name='+')
    recovery_operation = models.OneToOneField(StockOperation, on_delete=models.PROTECT, related_name='+')
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='sales_recovery_primary_transition'), models.UniqueConstraint(fields=['sale','before_revision'],name='sales_unique_recovery_revision')]


class SaleCostRevision(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    key = models.UUIDField(default=uuid.uuid4, unique=True)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='cost_revisions')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=500)
    before_revision = models.PositiveIntegerField()
    before_adjustment = models.DecimalField(max_digits=24, decimal_places=6)
    after_adjustment = models.DecimalField(max_digits=24, decimal_places=6)
    before = models.JSONField()
    after = models.JSONField()

    class Meta:
        ordering = ['-pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id__in=(1, 2)), name='sales_cost_revision_enabled_owner'), models.UniqueConstraint(fields=['sale', 'before_revision'], name='sales_unique_cost_revision')]


class SupplyInvoiceMatch(Immutable):
    key = models.UUIDField(default=uuid.uuid4, unique=True)
    origin = models.ForeignKey(SaleSupplyAllocation, related_name='invoice_matches', on_delete=models.PROTECT)
    purchase = models.ForeignKey('purchases.Purchase', on_delete=models.PROTECT)
    access_key = models.CharField(max_length=44)
    position = models.PositiveSmallIntegerField()
    purchase_revision = models.PositiveIntegerField()
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    provisional = models.DecimalField(max_digits=24, decimal_places=6)
    documented = models.DecimalField(max_digits=24, decimal_places=6)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gt=0, position__gt=0), name='positive_fiscal_match')]
        indexes = [models.Index(fields=['access_key', 'position'])]


class SupplyInvoiceRelease(Immutable):
    match = models.OneToOneField(SupplyInvoiceMatch, related_name='release', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=180)
    created_at = models.DateTimeField(auto_now_add=True)


class SupplyPosting(Immutable):
    match = models.ForeignKey(SupplyInvoiceMatch, related_name='postings', on_delete=models.PROTECT)
    incoming = models.OneToOneField(StockMovement, related_name='supply_receipt', on_delete=models.PROTECT)
    outgoing = models.OneToOneField(StockMovement, related_name='supply_issue', on_delete=models.PROTECT)
    revision = models.OneToOneField(SaleCostRevision, null=True, on_delete=models.PROTECT, related_name='supply_posting')
    reversal_of = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='reversal')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['match'], condition=models.Q(reversal_of__isnull=True),
                                               name='one_post_per_supply_match')]


class AgroCoverage(Immutable):
    """Part of an Agro sale issue priced by a Mercadovet invoice."""
    transfer = models.ForeignKey('purchases.GroupInvoiceTransfer', on_delete=models.PROTECT, related_name='coverages')
    consumption = models.ForeignKey(SaleConsumption, on_delete=models.PROTECT, related_name='agro_coverages')
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    provisional = models.DecimalField(max_digits=24, decimal_places=6)
    documented = models.DecimalField(max_digits=24, decimal_places=6)
    revision = models.OneToOneField(SaleCostRevision, null=True, on_delete=models.PROTECT, related_name='agro_coverage')

    @property
    def difference(self):
        return self.documented - self.provisional

    class Meta:
        default_permissions = ()
        ordering = ['pk']
        constraints = [
            models.UniqueConstraint(fields=['transfer', 'consumption'], name='agro_coverage_once'),
            models.CheckConstraint(condition=models.Q(quantity__gt=0, provisional__gte=0, documented__gte=0),
                                   name='agro_coverage_positive'),
        ]


class GroupReview(Immutable):
    """Append-only evidence recorded by the supplier. Current version wins."""
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT)
    sale = models.ForeignKey(Sale, null=True, on_delete=models.PROTECT)
    access_key = models.CharField(max_length=44, blank=True)
    decision = models.CharField(max_length=10, choices=[
        ('TAX', 'Imposto confirmado'), ('EXTERNAL', 'Venda externa'),
        ('INTERNAL', 'Venda interna'), ('PENDING', 'Reabrir conferência')])
    amount = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    evidence = models.CharField(max_length=500)
    source_digest = models.CharField(max_length=64)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    previous = models.OneToOneField('self', null=True, related_name='successor', on_delete=models.PROTECT)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=['company','access_key'], condition=models.Q(sale=None, previous=None),
                                    name='group_tax_first'),
            models.UniqueConstraint(fields=['sale'], condition=models.Q(previous=None), name='group_sale_first'),
            models.CheckConstraint(condition=(
                models.Q(sale=None, decision='TAX', amount__isnull=False, amount__gte=0, access_key__regex=r'^[0-9]{44}$') |
                models.Q(sale=None, decision='PENDING', amount=None, access_key__regex=r'^[0-9]{44}$') |
                models.Q(sale__isnull=False, decision__in=['EXTERNAL','PENDING'], amount=None, access_key='') |
                models.Q(sale__isnull=False, decision='INTERNAL', amount=None, access_key__regex=r'^[0-9]{44}$')
            ), name='group_review_shape'),
        ]


class AgroReturn(Immutable):
    """One returned sale line, with its original stock, revenue and cost references."""
    key = models.UUIDField(unique=True)
    item = models.ForeignKey(SaleItem, on_delete=models.PROTECT, related_name='partial_returns')
    operation = models.OneToOneField(StockOperation, on_delete=models.PROTECT, related_name='partial_return')
    title = models.ForeignKey('finance.FinancialTitle', null=True, on_delete=models.PROTECT,
                              related_name='partial_returns')
    correction = models.OneToOneField(SaleCorrection, on_delete=models.PROTECT, related_name='partial_return')
    cost_revision = models.OneToOneField(SaleCostRevision, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    amount = money('Valor líquido devolvido')
    cost = models.DecimalField(max_digits=24, decimal_places=6)
    tax = money('Redução de imposto')
    legs = models.JSONField()

    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gt=0, amount__gt=0, cost__gte=0,
                                                                  tax__gte=0), name='agro_return_values')]
