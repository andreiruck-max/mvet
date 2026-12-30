"""Read-only replenishment estimates; never place orders or change product status."""
from datetime import timedelta
from decimal import Decimal, ROUND_UP
from django import forms
from django.db.models import Max, Sum
from django.utils import timezone
from apps.purchases.models import PurchaseItem, Supplier
from .models import StockMovement, StockLocation
from .selectors import _catalog_rows
from .services import _require_owner


def planning_access(actor, company_id, *, export=False):
    from apps.accounts.company_access import has_company_permission
    scope = getattr(actor, '_mvet_company_scope', None)
    if scope is None:
        from django.conf import settings
        if company_id != 1 or getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
            return False
        allowed = actor.has_perm
    else:
        if scope.group or scope.company_ids != (company_id,):
            return False
        def allowed(code):
            return has_company_permission(actor, company_id, code)
    return (allowed('core.view_stock') and
            (allowed('core.operate_purchases') or allowed('core.view_purchase_reports')) and
            (not export or allowed('core.export_purchases')))


def last_suppliers(company_id, today):
    # Select the latest owner-specific purchase before filtering by supplier.
    return PurchaseItem.objects.filter(
        company_id=company_id, purchase__company_id=company_id, moves_stock=True,
        product__active=True, product__kind='SIMPLE', purchase__status='RECEIVED',
        purchase__acquisition_kind='NORMAL', purchase__date__lte=today,
        purchase__received_date__lte=today,
    ).order_by('product_id', '-purchase__date', '-purchase_id', '-pk').distinct('product_id')


class PlanningForm(forms.Form):
    location = forms.ModelChoiceField(label='Depósito', queryset=StockLocation.objects.filter(active=True))
    zero_days = forms.IntegerField(label='Fora de linha após (dias zerado)', min_value=1, max_value=3650, initial=30)
    history_days = forms.IntegerField(label='Histórico de vendas (dias)', min_value=1, max_value=3650, initial=30)
    coverage_days = forms.IntegerField(label='Comprar para (dias)', min_value=1, max_value=365, initial=30)
    q = forms.CharField(label='SKU ou nome', required=False)
    need = forms.ChoiceField(label='Exibir', choices=[('needed', 'Somente o que precisa comprar'),
                                                     ('all', 'Todos os produtos')], initial='needed')
    supplier = forms.ChoiceField(label='Fornecedor da última compra', required=False)
    grouping = forms.ChoiceField(label='Organizar por', choices=[('sku', 'SKU'), ('supplier', 'Fornecedor')], required=False)

    def __init__(self, *args, company_id=1, **kwargs):
        super().__init__(*args, **kwargs)
        suppliers = Supplier.objects.all()
        if company_id == 2:
            suppliers = suppliers.filter(pk__in=last_suppliers(2, timezone.localdate()).values(
                'purchase__supplier_id'))
        self.fields['supplier'].choices = [('', 'Todos os fornecedores'), ('unknown', 'Sem histórico de fornecedor')] + [
            (str(s.pk), str(s)) for s in suppliers]

    show_excluded = forms.BooleanField(label='Mostrar fora de linha', required=False)


def purchase_plan(*, location, zero_days, history_days, coverage_days, q='', show_excluded=False, need='all', supplier='', grouping='sku', today=None, company_id=1, actor=None):
    if company_id == 1:
        _require_owner(company_id, actor)
    elif company_id != 2 or not planning_access(actor, company_id):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    today = today or timezone.localdate()
    products = list(_catalog_rows({'positive': '0', 'q': q}, location,company_id=company_id).filter(kind='SIMPLE'))
    ids = [p.pk for p in products]
    moves = StockMovement.objects.filter(company_id=company_id,operation__company_id=company_id,location=location, product_id__in=ids)
    # Actual recording time is intentional: a backdated adjustment happened now.
    latest = dict(moves.exclude(quantity=0).values('product_id').annotate(last=Max('operation__created_at')).values_list('product_id', 'last'))
    sales = dict(moves.filter(operation__kind='SALE_OUT', operation__reversal__isnull=True,
        operation__date__gte=today-timedelta(days=history_days-1), operation__date__lte=today)
        .values('product_id').annotate(qty=Sum('quantity')).values_list('product_id', 'qty'))
    incoming = dict(PurchaseItem.objects.filter(company_id=company_id,purchase__company_id=company_id,product_id__in=ids, moves_stock=True,
        purchase__location=location, purchase__status='ORDERED')
        .values('product_id').annotate(qty=Sum('quantity')).values_list('product_id', 'qty'))
    # One query for all products; latest commercial purchase across all locations.
    last_purchases = {item.product_id: item for item in last_suppliers(company_id, today).filter(
        product_id__in=ids).select_related('purchase__supplier')}
    if supplier:
        products = [p for p in products if (p.pk not in last_purchases if supplier == 'unknown' else
            p.pk in last_purchases and str(last_purchases[p.pk].purchase.supplier_id) == str(supplier))]
    rows = []; excluded_count = 0; suggested_count = 0
    for product in products:
        last = latest.get(product.pk)
        days = max(0, (today-timezone.localdate(last)).days) if last else None
        excluded = product.stock_quantity == 0 and days is not None and days >= zero_days
        if excluded:
            excluded_count += 1
        sold = max(Decimal(0), -sales.get(product.pk, Decimal(0)))
        target = max(product.commercial_minimum, sold * Decimal(coverage_days) / Decimal(history_days))
        pending = incoming.get(product.pk, Decimal(0))
        suggested = Decimal(0) if excluded else max(Decimal(0), target-product.stock_quantity-pending).quantize(Decimal('1'), rounding=ROUND_UP)
        if suggested > 0:
            suggested_count += 1
        if excluded and not show_excluded:
            continue
        if need == 'needed' and suggested <= 0:
            continue
        rows.append({'product': product, 'days': days, 'excluded': excluded, 'sold': sold,
                     'pending': pending, 'suggested': suggested,
                     'last_purchase': last_purchases.get(product.pk)})
    if grouping == 'supplier':
        # Stable sorting preserves catalog SKU order within each supplier.
        rows.sort(key=lambda row: (row['last_purchase'] is None,
            str(row['last_purchase'].purchase.supplier).casefold() if row['last_purchase'] else '',
            row['last_purchase'].purchase.supplier_id if row['last_purchase'] else 0))
    return rows, {'suggested_count': suggested_count, 'excluded_count': excluded_count, 'product_count': len(products)}
