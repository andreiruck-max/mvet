from decimal import Decimal
from django.core.exceptions import PermissionDenied
from django.db import transaction
from .models import AuditLog, Company

def require(actor, permission):
    if not actor or not actor.is_active or not actor.has_perm(permission):
        raise PermissionDenied

def audit(actor, obj, operation, before=None, after=None):
    return AuditLog.objects.create(actor=actor, entity=obj._meta.label, entity_id=str(obj.pk),
        operation=operation, before=before or {}, after=after or {})

@transaction.atomic
def update_company(*, actor, name, minimum_margin, default_stock_location=None, expected_revision=None):
    from django.conf import settings
    from django.core.exceptions import ValidationError
    scope = getattr(actor, '_mvet_company_scope', None)
    if scope and (scope.group or scope.company_ids not in ((1,), (2,))):
        raise PermissionDenied
    if getattr(settings, 'COMPANY_CONTEXT_ENABLED', False) and scope is None:
        raise PermissionDenied
    owner = scope.company_ids[0] if scope else 1
    require(actor, "core.manage_configuration")
    if not isinstance(minimum_margin, Decimal):
        raise ValidationError("Margem deve ser Decimal.")
    from apps.inventory.services import domain_lock
    domain_lock()
    from apps.inventory.models import StockLocation
    if default_stock_location and not StockLocation.objects.filter(pk=default_stock_location.pk,active=True).exists():
        from django.core.exceptions import ValidationError
        raise ValidationError("Estoque padrão deve estar ativo.")
    company = Company.objects.select_for_update().get(pk=owner)
    if scope:
        if not company.active:
            raise PermissionDenied
        from django.contrib.auth import get_user_model
        from apps.accounts.models import UserCompanyAccess
        current = get_user_model().objects.select_for_update().get(pk=actor.pk)
        if not current.is_superuser:
            grant = UserCompanyAccess.objects.select_for_update().filter(
                company=company, user=current, active=True).first()
            if not grant:
                raise PermissionDenied
        current._mvet_company_scope = scope
        require(current, 'core.manage_configuration')
        if company.revision != expected_revision:
            raise ValidationError('Parâmetros alterados por outra sessão. Reabra as configurações.')
    before = {"name": company.name, "minimum_margin": str(company.minimum_margin), "default_stock_location": company.default_stock_location_id}
    company.name = name
    company.minimum_margin = minimum_margin
    company.default_stock_location = default_stock_location
    company.revision += 1
    company.full_clean()
    company.save(update_fields=["name", "minimum_margin", "default_stock_location", "updated_at", "revision"])
    audit(actor, company, "update_configuration", before,
          {"name": company.name, "minimum_margin": str(company.minimum_margin), "default_stock_location": company.default_stock_location_id})
    return company
