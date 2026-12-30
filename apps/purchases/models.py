import uuid
from decimal import Decimal
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from apps.products.models import Product
from apps.inventory.models import StockLocation, StockOperation, StockMovement


def money(label):
    return models.DecimalField(label,max_digits=18,decimal_places=2,default=0,validators=[MinValueValidator(0)])

class Supplier(models.Model):
    legal_name=models.CharField('Razão social / nome',max_length=240)
    trade_name=models.CharField('Nome fantasia',max_length=240,blank=True)
    document=models.CharField('CNPJ / CPF',max_length=18,blank=True)
    contact=models.CharField('Contato',max_length=120,blank=True)
    phone=models.CharField('Telefone',max_length=40,blank=True)
    email=models.EmailField('E-mail',blank=True)
    notes=models.TextField('Observações',blank=True,max_length=3000)
    active=models.BooleanField('Ativo',default=True)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        ordering=['legal_name','pk']
        constraints=[models.UniqueConstraint(fields=['document'],condition=~models.Q(document=''),name='purchase_supplier_document_unique')]
    def __str__(self):return self.trade_name or self.legal_name

class SupplierNote(models.Model):
    # Supplier.notes remains exclusively the historical Mercadovet text.
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT)
    text = models.TextField(blank=True, max_length=3000)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=['company', 'supplier'], name='supplier_note_per_owner'),
            models.CheckConstraint(condition=models.Q(company_id=2), name='supplier_note_agro'),
        ]


class Purchase(models.Model):
    taxes_reviewed = models.BooleanField('Conferência tributária histórica', default=False, editable=False)
    company=models.ForeignKey('core.Company',on_delete=models.PROTECT,default=1,editable=False)
    key=models.UUIDField(default=uuid.uuid4,editable=False)
    fingerprint=models.CharField(max_length=64,editable=False)
    revision=models.PositiveIntegerField(default=0,editable=False)
    supplier=models.ForeignKey(Supplier,on_delete=models.PROTECT,related_name='purchases',verbose_name='Fornecedor')
    supplier_document_snapshot = models.CharField(max_length=18, blank=True, default='', editable=False)
    document=models.CharField('NF / documento',max_length=60)
    series=models.CharField('Série',max_length=20,blank=True)
    date=models.DateField('Data da compra',db_index=True)
    location=models.ForeignKey(StockLocation,on_delete=models.PROTECT,verbose_name='Estoque de destino')
    account=models.ForeignKey('finance.FinancialAccount', null=True, blank=True, on_delete=models.PROTECT, verbose_name='Conta bancária prevista')
    acquisition_kind=models.CharField('Tipo de entrada', max_length=10, choices=[('NORMAL','Compra com financeiro'),('BONUS','Bonificação sem financeiro')], default='NORMAL')
    discount=money('Desconto (R$)')
    freight=money('Frete de aquisição (R$)')
    external_freight=money('Frete pago à transportadora fora da nota (R$)')
    other_costs=money('Outros custos de aquisição (R$)')
    products_total=money('Total dos produtos')
    total=money('Total da compra')
    notes=models.TextField('Observações',max_length=3000,blank=True)
    status=models.CharField(max_length=12,choices=[('DRAFT','Rascunho'),('ORDERED','Confirmada / a receber'),('RECEIVED','Recebida'),('CANCELLED','Cancelada')],default='DRAFT',db_index=True)
    received_date=models.DateField(null=True,editable=False)
    receipt=models.OneToOneField(StockOperation,null=True,on_delete=models.PROTECT,related_name='purchase_receipt',editable=False)
    reversal=models.OneToOneField(StockOperation,null=True,on_delete=models.PROTECT,related_name='purchase_reversal',editable=False)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='created_purchases')
    confirmed_by=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT,related_name='confirmed_purchases')
    received_by=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT,related_name='received_purchases')
    cancelled_by=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT,related_name='cancelled_purchases')
    created_at=models.DateTimeField(auto_now_add=True)
    confirmed_at=models.DateTimeField(null=True,editable=False)
    received_at=models.DateTimeField(null=True,editable=False)
    cancelled_at=models.DateTimeField(null=True,editable=False)
    cancellation_reason=models.CharField(max_length=500,blank=True)
    source=models.CharField(max_length=40,default='manual')
    external_id=models.CharField(max_length=120,blank=True)
    class Meta:
        ordering=['-date','-pk']
        constraints=[
            models.CheckConstraint(
                name='purchase_agro_origin_state',
                condition=models.Q(company_id=1) | (
                    models.Q(company_id=2, acquisition_kind__in=('NORMAL', 'BONUS'))
                    & (models.Q(source='manual', external_id='') |
                       (models.Q(source='bling') & ~models.Q(external_id='')))
                    & (
                        (models.Q(status='DRAFT', confirmed_by__isnull=True, confirmed_at__isnull=True)
                         | models.Q(status='CANCELLED', source='manual', confirmed_by__isnull=True,
                                   confirmed_at__isnull=True, receipt__isnull=True)
                        | models.Q(status__in=('ORDERED', 'RECEIVED', 'CANCELLED'),
                                    confirmed_by__isnull=False, confirmed_at__isnull=False))
                        & (models.Q(status='CANCELLED', cancelled_by__isnull=False, cancelled_at__isnull=False)
                           & ~models.Q(cancellation_reason='') |
                           models.Q(status__in=('DRAFT', 'ORDERED', 'RECEIVED'),
                                    cancelled_by__isnull=True, cancelled_at__isnull=True))
                        & (models.Q(status__in=('DRAFT','ORDERED','CANCELLED'), receipt__isnull=True,
                                    reversal__isnull=True, received_date__isnull=True,
                                    received_by__isnull=True, received_at__isnull=True)
                           | (models.Q(receipt__isnull=False, received_date__isnull=False,
                                       received_by__isnull=False, received_at__isnull=False)
                              & (models.Q(status='RECEIVED', reversal__isnull=True)
                                 | models.Q(status='CANCELLED', reversal__isnull=False))))
                    )
                )),
            models.CheckConstraint(
                condition=~models.Q(company_id=2, acquisition_kind='BONUS', status__in=('ORDERED','RECEIVED','CANCELLED'))
                | models.Q(total=0, account__isnull=True, freight=0, external_freight=0, other_costs=0, discount=0),
                name='purchase_agro_bonus_free'),
            models.UniqueConstraint(fields=['company','key'],name='purchase_owner_request_key'),
            models.UniqueConstraint(fields=['company','supplier','document','series'],name='purchase_owner_document'),
            models.CheckConstraint(condition=models.Q(discount__gte=0,freight__gte=0,other_costs__gte=0,products_total__gte=0,total__gte=0),name='purchase_nonnegative'),models.CheckConstraint(condition=models.Q(discount__lte=models.F('products_total')),name='purchase_discount_limit')]
        indexes=[models.Index(fields=['supplier','date'])]

    @property
    def acquisition_total(self):
        return self.total + self.external_freight

    @property
    def external_tax_total(self):
        return sum((item.st + item.difal for item in self.items.all()), Decimal('0.00'))

    @property
    def acquisition_total(self):
        return sum((item.allocated_total + item.nonstock_total for item in self.items.all()), Decimal('0.00'))

    @property
    def item_discounts(self):
        return sum((item.discount for item in self.items.all()), Decimal('0.00'))

class PurchaseItem(models.Model):
    company=models.ForeignKey('core.Company',on_delete=models.PROTECT,default=1,editable=False)
    purchase=models.ForeignKey(Purchase,on_delete=models.PROTECT,related_name='items')
    product=models.ForeignKey(Product,on_delete=models.PROTECT,null=True,blank=True)
    moves_stock=models.BooleanField('Movimentar estoque',default=True)
    category=models.ForeignKey('expenses.ChartOfAccount',on_delete=models.PROTECT,null=True,blank=True,related_name='purchase_items',verbose_name='Categoria sem estoque')
    category_snapshot=models.JSONField(default=dict,blank=True,editable=False)
    expense_date = models.DateField('Competência da despesa', null=True, blank=True)
    nonstock_total=money('Valor sem estoque')
    quantity=models.DecimalField('Quantidade',max_digits=18,decimal_places=4,validators=[MinValueValidator(Decimal('0.0001'))])
    unit_cost=models.DecimalField('Preço unitário (R$)',max_digits=24,decimal_places=6,validators=[MinValueValidator(0)])
    subtotal=money('Subtotal')
    discount=money('Desconto deste item (R$)')
    ncm=models.CharField('NCM fiscal',max_length=8,blank=True)
    ipi=money('IPI na NF (R$)')
    st=money('ICMS-ST de entrada, fora da NF (R$)')
    difal=money('DIFAL de entrada, fora da NF (R$)')
    invoice_other_tax=money('II / IPI devolvido incluídos na NF (R$)')
    invoice_st=money('ICMS-ST/FCP-ST incluído na NF (R$)')
    recoverable_tax=money('Créditos tributários recuperáveis (R$)')
    credit_evidence = models.CharField(
        'Referência do comprovante do crédito', max_length=200, blank=True, default='',
        help_text='Indique o documento ou a apuração contábil que comprova o valor deste item.',
    )
    fiscal_components=models.JSONField(default=dict,blank=True,editable=False)
    allocated_total=money('Valor incorporado ao estoque')
    landed_unit_cost=models.DecimalField(max_digits=24,decimal_places=6,default=0)
    sku_snapshot=models.CharField(max_length=60,blank=True)
    name_snapshot=models.CharField(max_length=240,blank=True)
    movement=models.OneToOneField(StockMovement,null=True,on_delete=models.PROTECT,editable=False)
    class Meta:
        ordering=['pk']
        constraints=[models.CheckConstraint(condition=models.Q(ipi__gte=0,st__gte=0,difal__gte=0,invoice_st__gte=0,invoice_other_tax__gte=0,recoverable_tax__gte=0),name='purchase_item_taxes_nonnegative'),models.CheckConstraint(condition=models.Q(company_id=1) | models.Q(movement__isnull=True) | models.Q(company_id=2, moves_stock=True),name='purchase_secondary_item_receipt'),models.CheckConstraint(condition=models.Q(discount__gte=0,discount__lte=models.F('subtotal')),name='purchase_item_discount_limit'),models.CheckConstraint(condition=models.Q(quantity__gt=0,unit_cost__gte=0,subtotal__gte=0,allocated_total__gte=0),name='purchase_item_nonnegative'),models.CheckConstraint(condition=models.Q(moves_stock=False,allocated_total=0)|models.Q(moves_stock=True,product__isnull=False,nonstock_total=0,category__isnull=True),name='purchase_item_stock_consistent'),models.CheckConstraint(condition=models.Q(nonstock_total__gte=0),name='purchase_item_nonstock_nonnegative')]

class PurchaseInstallment(models.Model):
    company=models.ForeignKey('core.Company',on_delete=models.PROTECT,default=1,editable=False)
    purchase=models.ForeignKey(Purchase,on_delete=models.PROTECT,related_name='installments')
    number=models.PositiveIntegerField()
    due_date=models.DateField('Vencimento',db_index=True)
    amount=money('Valor (R$)')
    status=models.CharField(max_length=12,choices=[('PENDING','Pendente'),('CANCELLED','Cancelada')],default='PENDING')
    notes=models.CharField('Observação',max_length=500,blank=True)
    class Meta:
        ordering=['number','pk']
        constraints=[models.CheckConstraint(condition=models.Q(company_id=1) | models.Q(status='PENDING') | models.Q(company_id=2, status='CANCELLED'),name='purchase_secondary_installment_status'),models.UniqueConstraint(fields=['purchase','number'],name='purchase_installment_number'),models.CheckConstraint(condition=models.Q(amount__gt=0),name='purchase_installment_positive')]
    @property
    def effective_amount(self):
        return self.financial_title.amount if hasattr(self, 'financial_title') else self.amount
    @property
    def effective_due_date(self):
        """Current cash forecast; due_date preserves the contractual schedule."""
        return self.financial_title.due_date if hasattr(self, 'financial_title') else self.due_date
    @property
    def display_status(self):
        if self.status=='CANCELLED':return 'Cancelada'
        if hasattr(self,'financial_title'):return self.financial_title.display_status
        if self.purchase.status=='DRAFT':return 'Planejada (rascunho)'
        return 'Vencida' if self.due_date<timezone.localdate() else 'Pendente'
    @property
    def remaining(self):
        return self.financial_title.remaining if hasattr(self,'financial_title') else self.amount


class PurchaseTaxObligation(models.Model):
    company = models.ForeignKey('core.Company', on_delete=models.PROTECT, editable=False)
    purchase = models.ForeignKey(Purchase, on_delete=models.PROTECT, related_name='tax_obligations')
    kind = models.CharField(max_length=5, choices=[('ST','ICMS-ST externo'),('DIFAL','DIFAL externo')])
    title = models.OneToOneField('finance.FinancialTitle', on_delete=models.PROTECT, related_name='purchase_tax_obligation')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['purchase','kind'],name='purchase_tax_obligation_unique'),
                       models.CheckConstraint(condition=models.Q(kind__in=['ST','DIFAL']),name='purchase_tax_obligation_kind')]


class GroupInvoiceDocument(models.Model):
    buyer = models.ForeignKey('core.Company', on_delete=models.PROTECT, related_name='incoming_group_documents')
    supplier = models.ForeignKey('core.Company', on_delete=models.PROTECT, related_name='outgoing_group_documents')
    access_key = models.CharField(max_length=44, unique=True)
    evidence = models.JSONField(editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(buyer_id=2, supplier_id=1),
                                              name='group_document_mercadovet_to_agro')]


class GroupInvoiceProduct(models.Model):
    document = models.ForeignKey(GroupInvoiceDocument, on_delete=models.PROTECT, related_name='product_links')
    position = models.PositiveIntegerField()
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    name_snapshot = models.CharField(max_length=240)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['document', 'position'], name='group_invoice_product_line')]


class GroupInvoiceTransfer(models.Model):
    document = models.OneToOneField(GroupInvoiceDocument, on_delete=models.PROTECT, related_name='transfer')
    outgoing = models.OneToOneField(StockOperation, on_delete=models.PROTECT, related_name='agro_issue')
    incoming = models.OneToOneField(StockOperation, on_delete=models.PROTECT, related_name='agro_receipt')
    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT)


class PurchaseExpenseClassification(models.Model):
    """Managerial override. The confirmed invoice item is immutable."""
    company = models.ForeignKey('core.Company', default=1, editable=False, on_delete=models.PROTECT)
    item = models.OneToOneField(PurchaseItem, on_delete=models.CASCADE, related_name='expense_override')
    category = models.ForeignKey('expenses.ChartOfAccount', null=True, on_delete=models.PROTECT)
    snapshot = models.JSONField(default=dict, blank=True)
    competence = models.DateField()
    revision = models.PositiveIntegerField(default=1)
