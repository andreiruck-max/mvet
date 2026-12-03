from datetime import timedelta
from decimal import Decimal
from django.db.models import OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from apps.inventory.models import StockMovement
from apps.inventory.services import _require_owner
from .models import Sale


def sale_shortfalls(sale, *, actor):
    """Quantity this issue took beyond its owner's stock at this location."""
    _require_owner(sale.company_id, actor)
    if not sale.stock_operation_id or not actor.has_perm('core.view_sales') or not actor.has_perm('core.view_stock'):
        return []

    earlier = (StockMovement.objects.filter(
        company_id=OuterRef('company_id'), product_id=OuterRef('product_id'),
        location_id=OuterRef('location_id'), pk__lt=OuterRef('pk'),
    ).order_by().values('company_id', 'product_id', 'location_id').annotate(total=Sum('quantity')))
    issues = (StockMovement.objects.filter(
        company_id=sale.company_id, operation_id=sale.stock_operation_id,
        operation__company_id=sale.company_id, operation__kind='SALE_OUT', quantity__lt=0,
    ).annotate(available_before=Coalesce('local_before_quantity', Subquery(earlier.values('total')), Decimal(0)))
      .values('pk', 'product__sku', 'location__name', 'quantity', 'available_before').order_by('pk'))
    rows = []
    for movement in issues:
        issued = -movement['quantity']
        shortfall = issued - max(movement['available_before'], 0)
        if shortfall > 0:
            rows.append({'movement_id': movement['pk'], 'sku': movement['product__sku'],
                         'location': movement['location__name'], 'issued': issued, 'shortfall': shortfall})
    return rows

def sales(data):
    rows=Sale.objects.select_related('channel')
    if data.get('q'):rows=rows.filter(Q(invoice_number__icontains=data['q'])|Q(items__product__sku__icontains=data['q'])|Q(items__product__name__icontains=data['q'])|Q(items__sku_snapshot__icontains=data['q'])|Q(items__name_snapshot__icontains=data['q'])).distinct()
    for field in ['channel','status','location']:
        if data.get(field):rows=rows.filter(**{field:data[field]})
    start,end=data.get('start'),data.get('end')
    today=timezone.localdate();period=data.get('period')
    if period=='today':start=end=today
    elif period=='yesterday':start=end=today-timedelta(days=1)
    elif period=='week':start=today-timedelta(days=today.weekday());end=today
    elif period=='month':start=today.replace(day=1);end=today
    elif period=='previous_month':end=today.replace(day=1)-timedelta(days=1);start=end.replace(day=1)
    elif period=='year':start=today.replace(month=1,day=1);end=today
    if start:rows=rows.filter(date__gte=start)
    if end:rows=rows.filter(date__lte=end)
    return rows.order_by(data.get('sort') or '-date','-pk')
