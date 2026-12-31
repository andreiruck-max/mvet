import hashlib
import json
import re
from datetime import timedelta
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from apps.core.services import audit, require
from .models import BackupEvidence, Notification, NotificationPreference, NotificationRead
from .selectors import allowed_kinds, visible, owner, configuration_for


def notification_lock():
    # Independent from stock/cash locks: notification failures cannot undo sales.
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [763820108])


def conditions(config, now, company_id=1):
    from apps.products.models import Product, CompanyProductPolicy
    from django.db.models import OuterRef, Subquery, Sum, Value, DecimalField
    from apps.inventory.models import StockBalance
    from decimal import Decimal
    from django.db.models.functions import Coalesce
    from apps.sales.models import Sale
    from apps.finance.models import FinancialTitle
    today = timezone.localdate(now)
    if config.stock:
        policies = CompanyProductPolicy.objects.filter(company_id=company_id,product_id=OuterRef('pk'))
        balances = StockBalance.objects.filter(company_id=company_id,product_id=OuterRef('pk')).values('product_id').annotate(total=Sum('quantity'))
        products = Product.objects.annotate(commercial_minimum=Coalesce(Subquery(policies.values('minimum')[:1]), F('minimum') if company_id == 1 else Value(Decimal(0))),
            owner_quantity=Coalesce(Subquery(balances.values('total')[:1]),Value(Decimal(0)),output_field=DecimalField(max_digits=18,decimal_places=4)))
        for p in products.filter(active=True, kind='SIMPLE', commercial_minimum__gt=0, owner_quantity__lte=F('commercial_minimum')).iterator():
            yield 'STOCK', p.pk, f'Estoque mínimo: {p.sku}', f'{p.name}: {p.owner_quantity} {p.unit} no total dos estoques da empresa; mínimo {p.commercial_minimum}.', 'WARNING'
    if config.margin:
        for sale in Sale.objects.filter(company_id=company_id,status='CONFIRMED').iterator():
            if sale.margin_label not in ('ALERTA', 'MARGEM NEGATIVA'):
                continue
            percent = f'{sale.margin_percent:.2f}%' if sale.margin_percent is not None else 'sem percentual (receita zero)'
            yield 'MARGIN', sale.pk, f'NF {sale.invoice_number}: {sale.margin_label.lower()}', f'Série {sale.invoice_series or "única"} · contribuição R$ {sale.contribution:.2f} · {percent}. Limite da venda: {sale.minimum_margin}%.', 'CRITICAL' if sale.contribution < 0 else 'WARNING'
    if config.due:
        for title in FinancialTitle.objects.filter(company_id=company_id,status='OPEN', amount__gt=F('settled'), due_date__lte=today+timedelta(days=config.due_days)).iterator():
            days = (title.due_date-today).days
            label = 'vencida' if days < 0 else ('vence hoje' if days == 0 else 'a vencer')
            yield 'DUE', title.pk, f'Conta {title.get_direction_display().lower()} · {label}', f'{title.description} · vencimento {title.due_date:%d/%m/%Y} · saldo R$ {title.remaining:.2f}.', 'CRITICAL' if days < 0 else ('WARNING' if days == 0 else 'INFO')
    if company_id == 1 and config.backup:
        last = BackupEvidence.objects.first()
        success = BackupEvidence.objects.filter(success=True).first()
        since = success.occurred_at if success else config.backup_started_at
        if last and not last.success:
            yield 'BACKUP', 1, 'Falha na execução do backup', f'Falha registrada em {timezone.localtime(last.occurred_at):%d/%m/%Y %H:%M}. Confira o processo de backup.', 'CRITICAL'
        elif since and now-since > timedelta(hours=config.backup_hours):
            yield 'BACKUP', 1, 'Backup sem confirmação recente', f'Nenhum sucesso registrado nas últimas {config.backup_hours} horas. Verifique o agendamento e os arquivos.', 'CRITICAL'


@transaction.atomic
def refresh():
    notification_lock()
    from django.conf import settings
    from apps.core.models import Company
    now = timezone.now()
    total = process_owner(1, now)
    if getattr(settings, 'COMPANY_CONTEXT_ENABLED', False) and Company.objects.filter(pk=2, active=True).exists():
        total += process_owner(2, now)
    return total


@transaction.atomic
def refresh_selected(*, actor):
    notification_lock()
    require(actor, 'core.manage_alerts')
    company_id = owner(actor)
    from apps.core.models import Company
    from django.shortcuts import get_object_or_404
    company = get_object_or_404(Company, pk=company_id, active=True)
    total = process_owner(company_id, timezone.now())
    audit(actor, company, 'notification_refresh', after={'company':company_id, 'active':total})
    return total


def process_owner(company_id, now):
    config = configuration_for(company_id, create=True)
    total = refresh_company(config, now, company_id)
    config.last_refresh = now
    config.save(update_fields=['last_refresh'])
    return total


def refresh_company(config, now, company_id):
    seen = []
    for kind, entity_id, title, description, severity in conditions(config, now, company_id):
        fingerprint = hashlib.sha256(json.dumps([title, description, severity], ensure_ascii=False).encode()).hexdigest()
        obj, created = Notification.objects.get_or_create(company_id=company_id, kind=kind, entity_id=entity_id,
            defaults=dict(title=title, description=description, severity=severity, fingerprint=fingerprint))
        if not created and (not obj.active or obj.fingerprint != fingerprint):
            obj.title, obj.description, obj.severity, obj.fingerprint = title, description, severity, fingerprint
            obj.revision += 1
            obj.active, obj.resolved_at = True, None
            obj.save()
        seen.append(obj.pk)
    Notification.objects.filter(company_id=company_id, active=True).exclude(pk__in=seen).update(active=False, resolved_at=now, updated_at=now)
    return len(seen)


@transaction.atomic
def mark_read(*, actor, pk, revision):
    notification_lock()
    obj = get_object_or_404(visible(actor), pk=pk, revision=revision)
    NotificationRead.objects.update_or_create(company_id=obj.company_id, notification=obj, user=actor, defaults={'revision': obj.revision})


@transaction.atomic
def preferences(*, actor, enabled):
    notification_lock()
    for kind in allowed_kinds(actor):
        obj, _ = NotificationPreference.objects.get_or_create(company_id=owner(actor), user=actor, kind=kind)
        before = obj.enabled
        obj.enabled = kind in enabled
        if before != obj.enabled:
            obj.save(update_fields=['enabled'])
            audit(actor, obj, 'notification_preference', {'enabled': before}, {'enabled': obj.enabled})


@transaction.atomic
def configure(*, actor, data):
    require(actor, 'core.manage_alerts')
    notification_lock()
    company_id = owner(actor)
    obj = configuration_for(company_id, create=True)
    fields = ('stock', 'margin', 'due', 'due_days')
    if company_id == 1:
        fields += ('backup', 'backup_hours')
    elif 'backup' in data or 'backup_hours' in data:
        raise ValidationError('O monitoramento de backup é exclusivo da administração da Mercadovet.')
    before = {k: getattr(obj, k) for k in fields}
    for key in fields:
        setattr(obj, key, data[key])
    if company_id == 1 and obj.backup and not before['backup']:
        obj.backup_started_at = timezone.now()
    obj.full_clean()
    obj.save()
    audit(actor, obj, 'notification_configuration', before, {k: getattr(obj, k) for k in fields})
    return obj


@transaction.atomic
def record_backup(*, success, size_bytes=0, sha256=''):
    if success and (size_bytes <= 0 or not re.fullmatch('[0-9a-f]{64}', sha256)):
        raise ValidationError('Sucesso exige tamanho positivo e SHA-256 do arquivo validado.')
    if not success and (size_bytes or sha256):
        raise ValidationError('Falha não deve registrar evidência de sucesso.')
    return BackupEvidence.objects.create(success=success, size_bytes=size_bytes, sha256=sha256)
