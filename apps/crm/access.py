"""Company grants for CRM operations and assignment."""
from .scope import current_company
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q

from apps.accounts.company_access import has_company_permission
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company

PERMISSION = 'core.operate_crm'


def can_operate(user, company_id=1):
    if not getattr(user, 'is_active', False) or company_id not in (1, 2):
        return False
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        return company_id == 1 and user.has_perm(PERMISSION)
    return has_company_permission(user, company_id, PERMISSION)


def owners(company_id=None):
    if company_id is None:
        company_id = current_company()
    users = get_user_model().objects.filter(is_active=True)
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        return users.filter(pk__in=[u.pk for u in users if u.has_perm(PERMISSION)]) if company_id == 1 else users.none()
    if company_id not in (1, 2) or not Company.objects.filter(pk=company_id, active=True).exists():
        return users.none()
    grants = UserCompanyAccess.objects.filter(company_id=company_id, active=True)
    # Rules use flat permission names including the app prefix.
    explicit = grants.filter(inherit_legacy=False, **{'rules__' + PERMISSION: True})
    eligible = Q(is_superuser=True) | Q(pk__in=explicit.values('user_id'))
    if company_id == 1:
        inherited = users.filter(pk__in=grants.filter(inherit_legacy=True).values('user_id'))
        eligible |= Q(pk__in=[u.pk for u in inherited if u.has_perm(PERMISSION)])
    return users.filter(eligible)


def report_users(history_ids):
    users = get_user_model().objects.order_by('username')
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        return users
    return users.filter(Q(pk__in=owners().values('pk')) | Q(pk__in=history_ids))
