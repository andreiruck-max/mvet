import uuid
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from apps.products.models import NamedActive, Product

class StockLocation(NamedActive): pass

class StockBalance(models.Model):
    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, default=1, editable=False)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='balances')
    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    value = models.DecimalField(max_digits=24, decimal_places=6, default=0)
    average_cost = models.DecimalField(max_digits=24, decimal_places=6, default=0)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['company','product','location'], name='unique_owner_stock_location'),
            models.CheckConstraint(condition=Q(average_cost__gte=0), name='stock_cost_nonnegative'),
            models.CheckConstraint(condition=Q(quantity__gt=0,value__gte=0)|Q(quantity__lt=0,value__lte=0)|Q(quantity=0,value=0), name='stock_value_sign')]

class Immutable(models.Model):
    class Meta: abstract = True
    def save(self,*args,**kwargs):
        if not self._state.adding: raise ValidationError('Registro imutável. Utilize estorno.')
        return super().save(*args,**kwargs)
    def delete(self,*args,**kwargs): raise ValidationError('Registro imutável. Utilize estorno.')

class StockOperation(Immutable):
    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, default=1, editable=False)
    key = models.UUIDField(default=uuid.uuid4, unique=True)
    fingerprint = models.CharField(max_length=64)
    kind = models.CharField(max_length=20, choices=[('SUPPLY_ISSUE','Fornecimento entre empresas'),('SUPPLY_RECEIPT','Recebimento entre empresas'),('RECONCILE','Conciliação de estoque'),('OPENING','Saldo inicial'),('RECEIPT','Entrada'),('ISSUE','Saída'),('ADJUST_IN','Ajuste: acréscimo'),('ADJUST_OUT','Ajuste: redução'),('TRANSFER','Transferência'),('SPLIT','Fracionamento'),('KIT_ISSUE','Saída de kit'),('REVALUE','Correção de custo'),('REVERSAL','Estorno'),('SALE_OUT','Venda'),('SALE_RETURN','Cancelamento de venda'),('PARTIAL_RETURN','Devolução parcial de venda'),('PUR_RECEIPT','Recebimento de compra'),('PUR_RETURN','Cancelamento de compra')])
    date = models.DateField(db_index=True)
    reason = models.CharField(max_length=500)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    reversal_of = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT, related_name='reversal')
    class Meta:
        ordering = ['-pk']

class StockMovement(Immutable):
    local_before_quantity = models.DecimalField(max_digits=18, decimal_places=4, null=True, editable=False)
    owner_before_quantity = models.DecimalField(max_digits=18, decimal_places=4, null=True, editable=False)
    owner_after_quantity = models.DecimalField(max_digits=18, decimal_places=4, null=True, editable=False)
    owner_before_value = models.DecimalField(max_digits=24, decimal_places=6, null=True, editable=False)
    owner_after_value = models.DecimalField(max_digits=24, decimal_places=6, null=True, editable=False)
    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, default=1, editable=False)
    cost_variance = models.DecimalField(max_digits=24, decimal_places=6, default=0, editable=False)
    before_local_average = models.DecimalField(max_digits=24, decimal_places=6, null=True, editable=False)
    operation = models.ForeignKey(StockOperation, on_delete=models.PROTECT, related_name='movements')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='movements')
    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=4)
    value = models.DecimalField(max_digits=24, decimal_places=6)
    unit_cost = models.DecimalField(max_digits=24, decimal_places=6)
    before_quantity = models.DecimalField(max_digits=18, decimal_places=4)
    after_quantity = models.DecimalField(max_digits=18, decimal_places=4)
    before_value = models.DecimalField(max_digits=24, decimal_places=6)
    after_value = models.DecimalField(max_digits=24, decimal_places=6)
    before_average = models.DecimalField(max_digits=24, decimal_places=6)
    after_average = models.DecimalField(max_digits=24, decimal_places=6)
    class Meta:
        ordering = ['pk']
        indexes = [
            models.Index(fields=['product','operation']),
            models.Index(fields=['company','product','location','id'], name='stock_owner_location_history'),
        ]
        constraints = [models.CheckConstraint(condition=(Q(owner_before_quantity__isnull=True,owner_after_quantity__isnull=True,owner_before_value__isnull=True,owner_after_value__isnull=True) |
                Q(owner_before_quantity__isnull=False,owner_after_quantity__isnull=False,owner_before_value__isnull=False,owner_after_value__isnull=False)),name='stock_owner_snapshot_complete')]


class OpeningImport(models.Model):
    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, default=1, editable=False)
    digest = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    report = models.JSONField(default=dict)
    class Meta:
        constraints = [models.CheckConstraint(condition=Q(company_id=1), name="opening_import_primary_company")]


class InventoryReconciliation(Immutable):
    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, default=1, editable=False)
    base_date = models.DateField(db_index=True)
    digest = models.CharField(max_length=64)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    report = models.JSONField()
    class Meta:
        constraints = [models.CheckConstraint(condition=Q(company_id__in=(1,2)), name="reconciliation_owner"),
                       models.UniqueConstraint(fields=['company','digest'], name='reconciliation_owner_digest')]

class InventorySnapshot(Immutable):
    company = models.ForeignKey('core.Company', null=True, on_delete=models.PROTECT, default=1)
    legacy = models.BooleanField(default=True, db_default=True)
    source_id = models.BigIntegerField(null=True, unique=True)
    day = models.DateField()
    version = models.PositiveIntegerField()
    generated = models.DateTimeField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    payload = models.JSONField()
    digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['company','day','legacy','version'], nulls_distinct=False,
                                    name='inventory_snapshot_scope_version'),
            models.CheckConstraint(condition=(Q(company_id=1) | Q(legacy=False, source_id=None)
                                    & (Q(company_id=2) | Q(company__isnull=True)))
                                    & (Q(legacy=False) | Q(company__isnull=False)), name='inventory_snapshot_scope'),
        ]
        default_permissions = ()
        ordering = ['-day', '-version']
