from datetime import date
from decimal import Decimal
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from apps.accounts.permissions import CAPABILITIES

class Company(models.Model):
    trade_name = models.CharField("Nome fantasia", max_length=180, blank=True)
    cnpj = models.CharField("CNPJ", max_length=14, null=True, blank=True, unique=True,
        validators=[RegexValidator(r"^[0-9]{14}$", "Informe 14 dígitos para o CNPJ.")])
    purchase_credit_policy = models.CharField(
        "Regra contábil para créditos nas compras", max_length=200, blank=True, default="",
        help_text="Indique a referência da orientação contábil aplicável a este CNPJ. Em branco, os créditos ficam desabilitados.",
    )
    active = models.BooleanField("Ativa", default=True)
    revision = models.PositiveIntegerField(default=0)

    @property
    def is_primary(self):
        return self.pk == 1

    name = models.CharField("Nome", max_length=180, default="Mercadovet Produtos Agroveterinários")
    cutover_date = models.DateField("Data de corte", default=date(2026, 9, 15), editable=False)
    minimum_margin = models.DecimalField("Alerta de margem (%)", max_digits=6, decimal_places=2,
        default=Decimal("10.00"), validators=[MinValueValidator(0), MaxValueValidator(100)])
    default_markup = models.DecimalField("Markup padrão (%)", max_digits=8, decimal_places=2, default=Decimal("35.00"), validators=[MinValueValidator(0)])
    default_stock_location = models.ForeignKey("inventory.StockLocation", verbose_name="Estoque padrão das vendas", null=True, blank=True, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Empresa"
        verbose_name_plural = "Empresa"
        permissions = [(code, definition[0]) for code, definition in CAPABILITIES.items()] + [
            ("manage_configuration", "Gerenciar configurações da empresa"),
            ("view_dashboard", "Visualizar indicadores consolidados"),
            ("view_dre", "Visualizar DRE gerencial"),
            ("view_costs", "Visualizar custos e margens"),
            ("view_finance", "Visualizar contas e saldos financeiros"),
            ("operate_purchases", "Cadastrar e receber compras"),
            ("view_purchase_reports", "Visualizar relatórios consolidados de compras"),
            ("operate_sales", "Lançar vendas operacionais"),
            ("operate_stock", "Lançar movimentações autorizadas de estoque"),
            ("operate_finance", "Lançar pagamentos e recebimentos"),
            ("operate_expenses", "Registrar e classificar despesas"),
            ("manage_expense_rules", "Gerenciar plano de contas e regras"),
            ("view_expense_reports", "Visualizar despesas consolidadas por competência"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(default_markup__gte=0), name="company_markup_nonnegative"),
            models.CheckConstraint(
                condition=models.Q(id=1) | models.Q(active=False) | models.Q(id=2, cnpj__isnull=False),
                name="company_active_primary_or_identified_agro",
            ),
            models.CheckConstraint(condition=models.Q(cnpj__isnull=True) | models.Q(cnpj__regex=r"^[0-9]{14}$"), name="company_cnpj_format"),
            models.CheckConstraint(condition=models.Q(minimum_margin__gte=0, minimum_margin__lte=100),
                                   name="valid_minimum_margin"),
        ]

    def __str__(self):
        return self.name

class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name="Usuário")
    occurred_at = models.DateTimeField("Data/hora", auto_now_add=True, db_index=True)
    entity = models.CharField("Entidade", max_length=120)
    entity_id = models.CharField("Identificador", max_length=80)
    operation = models.CharField("Operação", max_length=80)
    before = models.JSONField("Antes", default=dict)
    after = models.JSONField("Depois", default=dict)

    class Meta:
        verbose_name = "Registro de auditoria"
        verbose_name_plural = "Auditoria"
        ordering = ["-occurred_at", "-pk"]


class DashboardPreference(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, default=1, on_delete=models.PROTECT)
    card_order = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'company'], name='dashboard_order_owner')]


class Transition(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    source_database = models.CharField(max_length=63)
    checkpoint = models.CharField(max_length=17, blank=True)
    revision = models.PositiveBigIntegerField(default=0)
    last_success = models.DateTimeField(null=True)
    heartbeat = models.DateTimeField(null=True)
    lag_seconds = models.PositiveBigIntegerField(null=True)
    pending = models.PositiveBigIntegerField(null=True)
    inserted = models.PositiveBigIntegerField(default=0)
    updated = models.PositiveBigIntegerField(default=0)
    deleted = models.PositiveBigIntegerField(default=0)
    rejected = models.PositiveBigIntegerField(default=0)
    integrity = models.BooleanField(null=True)
    failed = models.BooleanField(default=False)
    command = models.CharField(max_length=10, blank=True)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name='only_mercadovet_transition')]


class TransitionIncident(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    position = models.CharField(max_length=17)
    reason = models.CharField(max_length=16, choices=[
        ('conflict', 'Conflito de registros'), ('schema', 'Estrutura incompatível'),
        ('connection', 'Falha de comunicação'), ('integrity', 'Inconsistência de dados')])

    class Meta:
        default_permissions = ()
