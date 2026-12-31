from django.db.models import Exists, OuterRef
from django.urls import reverse
from .models import Notification, NotificationRead, NotificationPreference, AlertConfiguration, AgroAlertConfiguration


def owner(user):
    scope = getattr(user, '_mvet_company_scope', None)
    if scope is None:
        return 1
    if scope.group or scope.company_ids not in ((1,), (2,)):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    return scope.company_ids[0]


def configuration_for(company_id, *, create=False):
    from django.core.exceptions import PermissionDenied
    if company_id not in (1, 2):
        raise PermissionDenied
    model = AlertConfiguration if company_id == 1 else AgroAlertConfiguration
    if create:
        return model.objects.get_or_create(pk=company_id)[0]
    return model.objects.filter(pk=company_id).first() or model(pk=company_id)


def allowed_kinds(user):
    if not user.is_authenticated or not user.is_active:
        return []
    permissions = {
        'STOCK': ('view_stock',),
        'MARGIN': ('view_margins',),
        'DUE': ('operate_finance', 'view_finance'),
        'BACKUP': ('manage_alerts',),
    }
    if getattr(user, '_mvet_company_scope', None):
        from apps.accounts.company_access import has_company_permission
        company = owner(user)
        if company == 2:
            permissions.pop('BACKUP')
            permissions['DUE'] = ('view_finance',)
            if not has_company_permission(user, company, 'core.view_sales_report'):
                permissions.pop('MARGIN')
        return [kind for kind, perms in permissions.items()
                if any(has_company_permission(user, company, 'core.' + code) for code in perms)]
    return [kind for kind, perms in permissions.items() if any(user.has_perm('core.' + p) for p in perms)]


def visible(user):
    kinds = allowed_kinds(user)
    disabled = set(NotificationPreference.objects.filter(company_id=owner(user), user=user, enabled=False).values_list('kind', flat=True)) if user.is_authenticated else set()
    config = configuration_for(owner(user))
    kinds = [k for k in kinds if k not in disabled and config and getattr(config, k.lower())]
    reads = NotificationRead.objects.filter(company_id=owner(user), user=user, notification=OuterRef('pk'), revision=OuterRef('revision')) if user.is_authenticated else NotificationRead.objects.none()
    return Notification.objects.filter(company_id=owner(user), kind__in=kinds).annotate(is_read=Exists(reads))


def destination(notification, titles=None, *, individual_sale=False, sales=None, scoped=False):
    def related(route):
        url = reverse(route, args=[notification.entity_id])
        return url + '?origin_company=' + str(notification.company_id) if scoped else url

    if notification.kind == 'STOCK':
        return related('product_detail')
    if notification.kind == 'MARGIN' and individual_sale:
        return related('sale_detail')
    if notification.company_id == 2:
        if notification.kind == 'MARGIN':
            from urllib.parse import urlencode
            sale = (sales or {}).get(notification.entity_id)
            url = reverse('agro_sales_report')
            if sale is None:
                return url
            return url + '?' + urlencode({'start':sale.date, 'end':sale.date,
                                          'status':'all', 'q':sale.invoice_number})
        from apps.finance.models import FinancialTitle
        title = (titles.get(notification.entity_id) if titles is not None else
                 FinancialTitle.objects.filter(company_id=2, pk=notification.entity_id).first())
        if title and (title.direction == 'PAY' or title.source == 'manual'):
            return reverse('agro_payment', args=[title.pk])
        if title and title.sale_id:
            return reverse('agro_receivable', args=[title.sale_id])
        return reverse('agro_receivables')
    routes = {'STOCK': 'product_detail', 'MARGIN': 'sale_detail', 'DUE': 'financial_title'}
    if notification.kind == 'BACKUP':
        return reverse('notification_configuration')
    return reverse(routes[notification.kind], args=[notification.entity_id])
