import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone
from .categories import CHOICES


def money(label, default=0):
    return models.DecimalField(label, max_digits=18, decimal_places=2, default=default)


class FinancialAccount(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT,
        default=1, editable=False, related_name='financial_accounts')
    name = models.CharField('Nome', max_length=120)
    institution = models.CharField('Instituição', max_length=120, blank=True)
    kind = models.CharField('Tipo', max_length=20, choices=[('BANK','Banco'),('WALLET','Carteira digital'),('CASH','Caixa'),('INVESTMENT','Investimento')])
    opening_balance = money('Saldo inicial (R$)')
    opening_date = models.DateField('Data do saldo inicial')
    active = models.BooleanField('Ativa', default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name','pk']
        constraints = [models.CheckConstraint(condition=models.Q(company_id__in=(1,2)),
            name='finance_account_supported_owner'), models.UniqueConstraint(fields=['company','name'], name='finance_account_company_name')]

    def __str__(self):
        return self.name


# Linked documents retain their original classification rules on insertion.
# Later managerial changes must go through the audited title revision trigger.
RECLASSIFIED = models.Q(revision__gt=0, category__in=[
    key for key, _ in CHOICES if key not in ('OPENING', 'OPERATING')
])


class FinancialTitle(models.Model):
    receipt_plan = models.JSONField(default=list, blank=True, editable=False)
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    DIRECTIONS = [('PAY','Pagar'),('RECEIVE','Receber')]
    CATEGORIES = CHOICES
    @property
    def counterparty_display(self):
        if self.counterparty.strip():
            return self.counterparty
        if self.purchase_installment_id:
            return str(self.purchase_installment.purchase.supplier)
        return ''

    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    fingerprint = models.CharField(max_length=64, blank=True, editable=False)
    direction = models.CharField('Tipo', max_length=8, choices=DIRECTIONS)
    description = models.CharField('Descrição', max_length=240)
    counterparty = models.CharField('Favorecido / cliente', max_length=240, blank=True)
    date = models.DateField('Data de origem')
    due_date = models.DateField('Vencimento', db_index=True)
    amount = money('Valor principal (R$)')
    settled = money('Principal liquidado')
    account = models.ForeignKey(FinancialAccount, null=True, blank=True, on_delete=models.PROTECT, verbose_name='Conta prevista')
    category = models.CharField('Classificação gerencial', max_length=20, choices=CATEGORIES, default='OTHER')
    opening = models.BooleanField('Pendência anterior ao corte', default=False)
    notes = models.CharField('Observação', max_length=500, blank=True)
    status = models.CharField(max_length=12, choices=[('OPEN','Aberto'),('CANCELLED','Cancelado')], default='OPEN')
    group_transfer = models.ForeignKey('purchases.GroupInvoiceTransfer', null=True, blank=True,
                                      on_delete=models.PROTECT, related_name='payables')
    purchase_installment = models.OneToOneField('purchases.PurchaseInstallment', null=True, blank=True, on_delete=models.PROTECT, related_name='financial_title')
    sale = models.OneToOneField('sales.Sale', null=True, blank=True, on_delete=models.PROTECT, related_name='financial_title')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    revision = models.PositiveIntegerField(default=0)
    source = models.CharField(max_length=30, default='manual')
    external_id = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['due_date','pk']
        constraints = [models.CheckConstraint(
            condition=models.Q(company_id=1, group_transfer__isnull=True) | models.Q(
                company_id=2, source='manual', direction__in=('PAY', 'RECEIVE'),
                fingerprint__regex='^[a-f0-9]{64}$', group_transfer__isnull=True,
                purchase_installment__isnull=True, sale__isnull=True, receipt_plan=[],
                external_id='', due_date__gte=models.F('date')
            ) & (models.Q(opening=True, category='OPENING') | models.Q(
                opening=False, category__in=[key for key, _ in CHOICES if key not in ('OPERATING', 'OPENING')]
            )) | models.Q(
                company_id=2, source='purchase_tax', direction='PAY',
                group_transfer__isnull=True, purchase_installment__isnull=True, sale__isnull=True,
                opening=False, external_id='', receipt_plan=[], due_date__gte=models.F('date')
            ) & (models.Q(category='PRINCIPAL') | RECLASSIFIED) | models.Q(
                company_id=2, source='expense', direction='PAY',
                group_transfer__isnull=True, purchase_installment__isnull=True, sale__isnull=True,
                opening=False, due_date__gte=models.F('date')
            ) & (models.Q(category__in=('OPERATING', 'OTHER')) | RECLASSIFIED) | models.Q(
                company_id=2, source='sale', direction='RECEIVE',
                sale__isnull=False, group_transfer__isnull=True, purchase_installment__isnull=True,
                account__isnull=True, opening=False, due_date__gte=models.F('date')
            ) & (models.Q(category='PRINCIPAL') | RECLASSIFIED) | models.Q(
                company_id=2, source='purchase', direction='PAY', group_transfer__isnull=True,
                purchase_installment__isnull=False, sale__isnull=True, opening=False
            ) & (models.Q(category__in=('PRINCIPAL','OPERATING','FINANCIAL','OTHER')) | RECLASSIFIED) | models.Q(source='purchase', direction='PAY', group_transfer__isnull=True,
                category='PRINCIPAL', purchase_installment__isnull=False, account__isnull=True,
                sale__isnull=True, opening=False, settled=0) | models.Q(company_id=2, group_transfer__isnull=False,
                source='group_invoice', direction='PAY', purchase_installment__isnull=True,
                account__isnull=True, sale__isnull=True, opening=False) & (models.Q(category='PRINCIPAL') | RECLASSIFIED),
            name='finance_agro_title_origin'), models.UniqueConstraint(fields=['group_transfer','external_id'],
            name='finance_group_transfer_term'), models.CheckConstraint(condition=models.Q(amount__gt=0, settled__gte=0, settled__lte=models.F('amount')), name='finance_title_amounts'), models.CheckConstraint(condition=models.Q(purchase_installment__isnull=True)|models.Q(sale__isnull=True), name='finance_single_origin')]
        indexes = [models.Index(fields=['status','due_date'])]

    @property
    def returned_amount(self):
        if self.company_id != 2 or self.source != 'sale':
            return Decimal(0)
        if hasattr(self, 'returned_total'):
            return self.returned_total
        return self.partial_returns.filter(operation__reversal=None).aggregate(value=models.Sum('amount'))['value'] or Decimal(0)

    @property
    def remaining(self):
        principal = self.amount - self.settled
        if self.company_id != 2 or self.source != 'sale':
            return principal
        return max(principal - self.returned_amount, Decimal('0.00'))

    @property
    def refunded(self):
        if self.company_id != 2 or self.source != 'sale' or not self.pk:
            return Decimal(0)
        if hasattr(self, 'refund_total'):
            return self.refund_total
        return self.refunds.filter(reversal=None).aggregate(value=models.Sum('actual'))['value'] or Decimal(0)

    @property
    def received_principal(self):
        if self.company_id != 2 or self.source != 'sale' or not self.pk:
            return self.settled
        if hasattr(self, 'received_total'):
            return self.received_total
        from django.db.models.functions import Greatest
        return self.operations.filter(kind='SETTLEMENT', reversal=None, date__lte=timezone.localdate()).aggregate(
            value=models.Sum(Greatest(models.F('principal') - models.F('discount'), Decimal(0)))
        )['value'] or Decimal(0)

    def credit_for(self, net_amount):
        excess = self.settled - net_amount
        if excess <= 0:
            return Decimal(0)
        return max(Decimal(0), min(excess, self.received_principal) - self.refunded)

    @property
    def customer_credit(self):
        return self.credit_for(self.amount - self.returned_amount)

    @property
    def next_due(self):
        if not self.receipt_plan:
            from .installments import effective_dates
            return effective_dates(self)[0]
        from .installments import breakdown
        return next((part['due'] for part in breakdown(self) if part['balance']), None)

    @property
    def display_status(self):
        if self.status=='CANCELLED': return 'Cancelado'
        if self.customer_credit: return 'Crédito do cliente'
        future = self.future_settlement if hasattr(self, 'future_settlement') else (
            self.settled and self.operations.filter(kind='SETTLEMENT', date__gt=timezone.localdate(), reversal__isnull=True).exists())
        if future: return 'Baixa futura' if not self.remaining else 'Parcial · baixa futura'
        if not self.remaining: return 'Pago' if self.direction=='PAY' else 'Recebido'
        if self.next_due and self.next_due<timezone.localdate(): return 'Vencido (parcial)' if self.settled else 'Vencido'
        return 'Parcial' if self.settled else 'Pendente'


class FinancialOperation(models.Model):
    receipt_number = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    fingerprint = models.CharField(max_length=64)
    kind = models.CharField(max_length=12, choices=[('SETTLEMENT','Liquidação'),('TRANSFER','Transferência'),('REVERSAL','Estorno'),
        ('REFUND','Reembolso'),('COMMISSION','Comissão'),('CASH_UNDO','Estorno de saída')])
    status = models.CharField(max_length=10, choices=[('POSTED','Realizado'),('PLANNED','Previsto'),('CANCELLED','Cancelado')], default='POSTED')
    date = models.DateField('Data', db_index=True)
    description = models.CharField('Descrição', max_length=500)
    title = models.ForeignKey(FinancialTitle, null=True, blank=True, on_delete=models.PROTECT, related_name='operations')
    credit_title = models.ForeignKey(FinancialTitle, null=True, blank=True, related_name='refunds',
                                     on_delete=models.PROTECT)
    commission_payment = models.OneToOneField('commissions.AgroPayment', null=True, blank=True,
                                              related_name='bank_operation', on_delete=models.PROTECT)
    principal = money('Principal baixado')
    interest = money('Juros / acréscimos')
    discount = money('Desconto / abatimento')
    actual = money('Valor efetivo')
    reversal_of = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT, related_name='reversal')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date','-pk']
        constraints = [models.UniqueConstraint(fields=['company','id'], name='finance_operation_owner_key'), models.CheckConstraint(condition=(
            models.Q(credit_title=None, commission_payment=None) & (
                models.Q(company_id=1) & ~models.Q(kind__in=['REFUND','COMMISSION','CASH_UNDO']) |
                models.Q(company_id=2, kind='TRANSFER', status__in=('POSTED','PLANNED','CANCELLED'),
                         title=None, reversal_of=None, principal=0, interest=0, discount=0, actual__gt=0) |
                models.Q(company_id=2, status='POSTED') & (
                    models.Q(kind='SETTLEMENT', title__isnull=False, reversal_of=None) |
                    models.Q(kind='REVERSAL', title=None, reversal_of__isnull=False)))
            | models.Q(company_id=2, status='POSTED', title=None, actual__gt=0, principal=0, interest=0, discount=0) & (
                models.Q(kind='REFUND', credit_title__isnull=False, commission_payment=None, reversal_of=None) |
                models.Q(kind='COMMISSION', commission_payment__isnull=False, credit_title=None, reversal_of=None) |
                models.Q(kind='CASH_UNDO', credit_title=None, reversal_of__isnull=False))), name='finance_supported_operation'), models.CheckConstraint(condition=models.Q(principal__gte=0,interest__gte=0,discount__gte=0,actual__gte=0), name='finance_operation_nonnegative')]


    @property
    def statement_title(self):
        return self.reversal_of.title if self.reversal_of_id else self.title

    @property
    def display_status(self):
        if self.status == 'POSTED' and self.date > timezone.localdate():
            return 'Registrada para data futura'
        return self.get_status_display()


class FinancialEntry(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    operation = models.ForeignKey(FinancialOperation, on_delete=models.PROTECT, related_name='entries')
    account = models.ForeignKey(FinancialAccount, on_delete=models.PROTECT, related_name='entries')
    amount = money('Valor com sinal')

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id__in=(1,2)), name='finance_supported_entry'), models.UniqueConstraint(fields=['operation','account'], name='finance_one_leg_per_account'),models.CheckConstraint(condition=~models.Q(amount=0), name='finance_entry_nonzero')]


class FinancialTitleRevision(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    title = models.ForeignKey(FinancialTitle, on_delete=models.PROTECT, related_name='edits')
    number = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    before = models.JSONField()
    after = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def changes(self):
        from .editing import LABELS
        return [(label, self.before.get(key), self.after.get(key)) for key, label in LABELS.items()
                if self.before.get(key) != self.after.get(key)]

    class Meta:
        ordering = ['-number']
        constraints = [models.CheckConstraint(condition=models.Q(company_id__in=(1,2)), name='finance_revision_supported_owner'), models.UniqueConstraint(fields=['title','number'], name='finance_title_revision_unique')]


class DuePayment(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, default=1, editable=False)
    title = models.OneToOneField(FinancialTitle, on_delete=models.PROTECT, related_name='due_payment')
    account = models.ForeignKey(FinancialAccount, null=True, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)
    message = models.CharField(max_length=500, blank=True)
    operation = models.ForeignKey(FinancialOperation, null=True, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(company_id=1), name='finance_due_payment_primary_transition')]


class ReceiptReschedule(models.Model):
    title = models.ForeignKey(FinancialTitle, on_delete=models.PROTECT, related_name='reschedules')
    revision = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=300)
    before = models.JSONField()
    after = models.JSONField()
    balances = models.JSONField()

    class Meta:
        default_permissions = ()
        ordering = ['-revision']
        constraints = [models.UniqueConstraint(fields=['title','revision'], name='unique_receipt_reschedule')]

    @property
    def changes(self):
        from datetime import date
        for number, (old, new, balance) in enumerate(zip(self.before, self.after, self.balances), 1):
            if old != new:
                yield number, date.fromisoformat(old), date.fromisoformat(new), Decimal(balance)
