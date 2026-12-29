from django.conf import settings
from django.core.exceptions import PermissionDenied


def dashboard_company(user):
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        return 1
    scope = getattr(user, '_mvet_company_scope', None)
    if not scope or scope.group or scope.company_ids not in ((1,), (2,)):
        raise PermissionDenied
    return scope.company_ids[0]
