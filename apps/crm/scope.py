"""Scope synchronous CRM views to the company validated by middleware."""
from contextvars import ContextVar
from functools import wraps

from django.conf import settings
from django.core.exceptions import PermissionDenied

_company = ContextVar('crm_company', default=1)


def current_company():
    return _company.get()


def company_view(view):
    @wraps(view)
    def scoped(request, *args, **kwargs):
        scope = getattr(request, 'company_scope', None)
        if getattr(settings, "COMPANY_CONTEXT_ENABLED", False) and (
            not scope or scope.group or scope.company_ids not in ((1,), (2,))
        ):
            raise PermissionDenied
        token = _company.set(scope.company_ids[0] if scope else 1)
        try:
            return view(request, *args, **kwargs)
        finally:
            _company.reset(token)
    return scoped
