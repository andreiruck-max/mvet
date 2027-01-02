import uuid
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from apps.inventory.models import Immutable

def money():
    return models.DecimalField(max_digits=18, decimal_places=2, default=0)

def rate(**kwargs):
    return models.DecimalField('Percentual (%)', max_digits=7, decimal_places=4,
        validators=[MinValueValidator(0), MaxValueValidator(100)], **kwargs)

class CommissionSettings(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    default_rate = rate(default=0)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='commission_settings_primary_transition'), models.CheckConstraint(condition=models.Q(id=1), name='commission_single_settings'),
            models.CheckConstraint(condition=models.Q(default_rate__gte=0, default_rate__lte=100), name='commission_default_rate')]

class Payee(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    name = models.CharField('Nome', max_length=180)
    kind = models.CharField('Tipo', max_length=20, choices=[('EMPLOYEE','Vendedor interno'),('REP','Representante'),('PARTNER','Parceiro comercial (base produtos)'),('PARTNER_PROFIT','Parceiro comercial (% do lucro)'),('OTHER','Outro')], default='EMPLOYEE')
    user = models.OneToOneField(settings.AUTH_USER_MODEL, verbose_name='Usuário para consulta (opcional)', null=True, blank=True, on_delete=models.PROTECT)
    default_rate = rate(null=True, blank=True)
    active = models.BooleanField('Ativo', default=True)
    class Meta:
        ordering = ['name','pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='commission_payee_primary_transition'), models.CheckConstraint(condition=models.Q(default_rate__isnull=True)|models.Q(default_rate__gte=0,default_rate__lte=100), name='commission_payee_rate')]
    def __str__(self): return self.name

class CommissionPlan(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)

    @property
    def sale_value(self):
        return self.sale.products_amount - self.sale.discount + self.sale.shipping_received

    sale = models.OneToOneField('sales.Sale', on_delete=models.PROTECT, related_name='commission_plan')
    payee = models.ForeignKey(Payee, on_delete=models.PROTECT, related_name='plans')
    customer = models.CharField('Cliente', max_length=240, blank=True)
    rate = rate()
    rate_source = models.CharField(max_length=20, choices=[('MANUAL','Manual na venda'),('PAYEE','Padrão do comissionado'),('DEFAULT','Padrão global')])
    basis = models.CharField(max_length=12, choices=[('PRODUCTS', 'Produtos − descontos'), ('PROFIT', 'Lucro da venda')], default='PRODUCTS')
    base = money()
    total = money()
    override_total = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    cancelled = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='commission_plan_primary_transition'), models.CheckConstraint(condition=models.Q(base__gte=0,total__gte=0,rate__gte=0,rate__lte=100), name='commission_plan_values')]

class Installment(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    plan = models.ForeignKey(CommissionPlan, on_delete=models.PROTECT, related_name='installments')
    number = models.PositiveIntegerField()
    due_date = models.DateField()
    amount = money()
    forecast = money()
    class Meta:
        ordering = ['number','pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='commission_installment_primary_transition'), models.UniqueConstraint(fields=['plan','number'], name='commission_installment_number'),
            models.CheckConstraint(condition=models.Q(amount__gt=0,forecast__gte=0), name='commission_installment_values')]
    def __str__(self): return f'{self.plan.sale.reference} · parcela {self.number}'

class Command(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    key = models.UUIDField(default=uuid.uuid4, unique=True)
    fingerprint = models.CharField(max_length=64)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    kind = models.CharField(max_length=24)
    reason = models.CharField(max_length=500)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='commission_command_primary_transition')]

class Entry(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    installment = models.ForeignKey(Installment, on_delete=models.PROTECT, related_name='entries')
    command = models.ForeignKey(Command, on_delete=models.PROTECT, related_name='entries')
    date = models.DateField(db_index=True)
    received = money()
    released = money()
    reversal_of = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT, related_name='reversal')
    terms = models.JSONField(default=dict)
    def save(self,*args,**kwargs):
        if self._state.adding:
            plan=self.installment.plan
            self.terms={'sale_value':str(plan.sale_value),'basis':plan.basis,'base':str(plan.base),'rate':str(plan.rate),'source':plan.rate_source,
                'total':str(plan.total),'installment_forecast':str(self.installment.forecast),
                'installment_amount':str(self.installment.amount)}
        return super().save(*args,**kwargs)
    class Meta:
        ordering = ['date','pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='commission_entry_primary_transition'), models.CheckConstraint(condition=~models.Q(received=0,released=0),name='commission_entry_nonzero')]

class Payment(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    payee = models.ForeignKey(Payee, on_delete=models.PROTECT, related_name='payments')
    command = models.OneToOneField(Command, on_delete=models.PROTECT, related_name='payment')
    date = models.DateField(db_index=True)
    period = models.DateField()
    amount = money()
    method = models.CharField('Forma de pagamento', max_length=100)
    reversal_of = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT, related_name='reversal')
    class Meta:
        ordering = ['-date','-pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='commission_payment_primary_transition'), models.CheckConstraint(condition=models.Q(amount__gt=0,reversal_of__isnull=True)|models.Q(amount__lt=0,reversal_of__isnull=False),name='commission_payment_sign')]

class Allocation(Immutable):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name='allocations')
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, related_name='allocations')
    amount = money()
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='commission_allocation_primary_transition'), models.UniqueConstraint(fields=['payment','entry'], name='commission_payment_entry'),
            models.CheckConstraint(condition=~models.Q(amount=0),name='commission_allocation_nonzero')]


class TitleLink(Immutable):
    title = models.OneToOneField('finance.FinancialTitle', on_delete=models.PROTECT, related_name='commission_link')
    payee = models.ForeignKey(Payee, on_delete=models.PROTECT, related_name='title_links')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()


class AgroPartner(Immutable):
    """Separate registry so the legacy Mercadovet reports cannot select Agro partners."""
    name = models.CharField('Comissionado', max_length=180, unique=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return self.name


class AgroProfile(models.Model):
    partner = models.OneToOneField(AgroPartner, related_name='profile', on_delete=models.PROTECT)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, related_name='agro_commission_profile',
                                null=True, blank=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20, choices=Payee._meta.get_field('kind').choices)
    active = models.BooleanField(default=True)
    percent = rate(null=True, blank=True)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=models.Q(percent__gte=0, percent__lte=100),
                                               name='agro_profile_rate')]

    @property
    def basis(self):
        return 'PROFIT' if self.kind == 'PARTNER_PROFIT' else 'PRODUCTS'


class AgroDefault(Immutable):
    percent = rate()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=models.Q(percent__gte=0, percent__lte=100),
                                               name='agro_default_rate')]


class AgroSaleChoice(Immutable):
    sale = models.ForeignKey('sales.Sale', related_name='agro_choices', on_delete=models.PROTECT)
    revision = models.PositiveIntegerField()
    partner = models.ForeignKey(AgroPartner, null=True, blank=True, on_delete=models.PROTECT)
    fixed_total = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=['sale','revision'], name='agro_choice_revision'),
            models.CheckConstraint(condition=models.Q(fixed_total__gte=0), name='agro_choice_value'),
        ]


class AgroRule(Immutable):
    source = models.CharField(max_length=12, default='CHANNEL', choices=[
        ('CHANNEL', 'Canal'), ('INHERIT', 'Cadastro'), ('PAYEE', 'Individual'),
        ('DEFAULT', 'Geral da Agro'), ('FIXED', 'Fixa'), ('MANUAL', 'Percentual manual')])
    fixed_total = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    channel = models.ForeignKey('sales.SalesChannel', on_delete=models.PROTECT)
    partner = models.ForeignKey(AgroPartner, null=True, on_delete=models.PROTECT)
    basis = models.CharField(max_length=8, choices=[('PROFIT', 'Lucro antes da comissão'),
                                                   ('PRODUCTS', 'Produtos menos desconto')])
    percent = rate()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=(
            models.Q(partner__isnull=True, percent=0) |
            models.Q(partner__isnull=False, percent__gte=0, percent__lte=100)
        ) & models.Q(basis__in=('PROFIT', 'PRODUCTS')), name='agro_rule_rate'),
            models.CheckConstraint(condition=(
                models.Q(source='FIXED', fixed_total__isnull=False, fixed_total__gte=0, partner__isnull=False)
                | models.Q(source__in=('PAYEE','DEFAULT','INHERIT','MANUAL'), fixed_total=None, partner__isnull=False)
                | models.Q(source='CHANNEL', fixed_total=None)
            ), name='agro_rule_source')]


class AgroPlan(Immutable):
    sale = models.OneToOneField('sales.Sale', on_delete=models.PROTECT, related_name='agro_plan')
    rule = models.ForeignKey(AgroRule, on_delete=models.PROTECT)
    original = money()
    # Null on plans bound at confirmation, including all existing plans.
    assigned_at = models.DateTimeField(null=True, editable=False)
    assignment_key = models.UUIDField(null=True, unique=True, editable=False)
    assignment_fingerprint = models.CharField(max_length=64, null=True, editable=False)
    assigned_terms = models.JSONField(null=True, editable=False)
    assigned_customer = models.CharField(max_length=240, null=True, editable=False)

    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=(
            models.Q(assigned_at=None, assignment_key=None, assignment_fingerprint=None,
                     assigned_terms__isnull=True, assigned_customer=None)
            | models.Q(assigned_at__isnull=False, assignment_key__isnull=False,
                       assignment_fingerprint__isnull=False, assigned_terms__isnull=False,
                       assigned_customer__isnull=False)
        ), name='agro_assignment_complete')]

    @property
    def contract(self):
        from .agro_contracts import conditions
        return conditions(self)


class AgroPlanRevision(Immutable):
    plan = models.ForeignKey(AgroPlan, related_name='revisions', on_delete=models.PROTECT)
    revision = models.PositiveIntegerField()
    sale_revision = models.PositiveIntegerField()
    kind = models.CharField(max_length=10, choices=[('ADJUST', 'Condições'), ('SCHEDULE', 'Parcelas')])
    key = models.UUIDField(unique=True)
    fingerprint = models.CharField(max_length=64)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    before = models.JSONField()
    after = models.JSONField()

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=['plan', 'revision'], name='agro_contract_version'),
            models.CheckConstraint(condition=models.Q(kind__in=('ADJUST', 'SCHEDULE'), revision__gt=0),
                                   name='agro_contract_kind'),
        ]


class AgroTitleLink(Immutable):
    partner = models.ForeignKey(AgroPartner, on_delete=models.PROTECT, related_name='title_links')
    title = models.OneToOneField('finance.FinancialTitle', on_delete=models.PROTECT,
                                 related_name='agro_commission_link')
    reason = models.CharField(max_length=500)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()


class AgroPayment(Immutable):
    title_operation = models.OneToOneField('finance.FinancialOperation', on_delete=models.PROTECT,
                                           null=True, blank=True, related_name='agro_title_payment')
    partner = models.ForeignKey(AgroPartner, on_delete=models.PROTECT)
    key = models.UUIDField(unique=True, default=uuid.uuid4)
    amount = money()
    reason = models.CharField(max_length=500)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    reversal_of = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='reversal')

    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=(
            models.Q(amount__gt=0, reversal_of__isnull=True) |
            models.Q(amount__lt=0, reversal_of__isnull=False)), name='agro_payment_sign')]


class AgroClosing(Immutable):
    partner = models.ForeignKey(AgroPartner, on_delete=models.PROTECT, related_name='closings')
    month = models.DateField()
    snapshot = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=['partner', 'month'], name='agro_one_closing')]
