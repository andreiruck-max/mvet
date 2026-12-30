from decimal import Decimal
from django.db.models import Q, F
from apps.products.models import Product
from .services import _require_owner

def search_products(rows, query):
    query = query.strip()
    if not query:
        return rows
    if query.isdecimal() or rows.filter(sku__iexact=query).exists():
        return rows.filter(sku__iexact=query)
    return rows.filter(Q(name__icontains=query) | Q(sku__istartswith=query))


def selected_location(params, *, company_id=1):
    _require_owner(company_id)
    from apps.core.models import Company
    from .models import StockLocation
    locations = list(StockLocation.objects.all())
    raw = params.get('location', '')
    if raw:
        match = next((loc for loc in locations if str(loc.pk) == raw), None)
        if match is None:
            from django.core.exceptions import ValidationError
            raise ValidationError('Depósito inválido.')
        return match, locations
    default = Company.objects.filter(pk=company_id).values_list('default_stock_location_id', flat=True).first()
    chosen = next((loc for loc in locations if loc.pk == default and loc.active), None)
    chosen = chosen or next((loc for loc in locations if loc.name == 'Estoque Mercadovet' and loc.active), None)
    return chosen or next((loc for loc in locations if loc.active), None), locations


def catalog(params, location=None, *, company_id=1, include_value=False):
    _require_owner(company_id)
    return _catalog_rows(params, location, company_id=company_id, include_value=include_value)


def _catalog_rows(params, location, *, company_id, include_value=False):
    from django.db.models import DecimalField, FilteredRelation, OuterRef, Prefetch, Subquery, Value
    from django.db.models.functions import Coalesce
    rows = Product.objects.select_related('brand', 'category')
    rows = search_products(rows, params.get('q', ''))
    if location is None and company_id == 1:
        location, _ = selected_location(params,company_id=company_id)
    field = DecimalField(max_digits=18, decimal_places=4)
    from apps.products.models import CompanyProductPolicy
    rows = rows.prefetch_related(Prefetch("company_policies", queryset=CompanyProductPolicy.objects.filter(company_id=company_id), to_attr="_commercial_policies"))
    policies = CompanyProductPolicy.objects.filter(company_id=company_id,product_id=OuterRef('pk'))
    rows = rows.annotate(commercial_minimum=Coalesce(Subquery(policies.values('minimum')[:1]), F('minimum') if company_id == 1 else Value(Decimal(0)),output_field=field))
    # Unique (company, product, location): the two export tables read the same booked position.
    money = DecimalField(max_digits=24, decimal_places=6)
    rows = rows.alias(local_position=FilteredRelation('balances', condition=Q(
        balances__company_id=company_id, balances__location_id=location.pk if location else None,
    ))).annotate(
        stock_position_id=F('local_position__pk'),
        stock_cost=Coalesce('local_position__average_cost', Value(Decimal(0)), output_field=money),
        stock_quantity=Coalesce('local_position__quantity', Value(Decimal(0)), output_field=field),
    )
    if company_id == 2 and location is not None:
        # Virtual availability must be known before filtering, sorting or paging.
        from django.db.models import Case, When
        from django.db.models.functions import Floor, Greatest
        from apps.products.models import ProductComposition
        from .models import StockBalance
        local = StockBalance.objects.filter(company_id=company_id, location=location,
                                            product_id=OuterRef('component_id'))
        kits = ProductComposition.objects.filter(kit_id=OuterRef('pk')).annotate(
            units=Floor(Coalesce(Subquery(local.values('quantity')[:1]), Value(Decimal(0)),
                                 output_field=field) / F('quantity'))).order_by('units')
        rows = rows.annotate(stock_quantity=Case(
            When(kind='KIT', then=Greatest(Value(Decimal(0)), Subquery(kits.values('units')[:1]),
                                           output_field=field)),
            default=F('stock_quantity'), output_field=field))
    if include_value:
        rows = rows.annotate(stock_value=Coalesce('local_position__value', Value(Decimal(0)), output_field=money))
    if params.get('status', 'active') == 'active': rows = rows.filter(active=True)
    if params.get('status') == 'inactive': rows = rows.filter(active=False)
    if params.get('positive', '1') == '1': rows = rows.filter(stock_quantity__gt=0)
    if params.get('low') == '1': rows = rows.filter(kind='SIMPLE', stock_quantity__lte=F('commercial_minimum'))
    order = params.get('sort', 'sku')
    if order not in {'name', 'sku', 'quantity', '-quantity'}: order = 'sku'
    if order == 'sku':
        return order_by_sku(rows)
    if order in {'quantity', '-quantity'}: order = order.replace('quantity', 'stock_quantity')
    return rows.order_by(order, 'pk')


def location_values(product, *, company_id=1):
    _require_owner(company_id)
    return dict(product.balances.filter(company_id=company_id).values_list('location_id', 'value'))


def _authorize_read(actor, company_id):
    from .services import stock_scope
    from apps.core.services import require
    from django.core.exceptions import PermissionDenied
    if company_id == 1:
        return _require_owner(company_id, actor)
    if company_id != 2 or stock_scope(actor) != company_id:
        raise PermissionDenied
    require(actor, 'core.view_stock')


def stock_totals(locations, *, company_id=1, actor=None):
    _authorize_read(actor, company_id)
    if company_id == 2:
        from apps.core.services import require
        require(actor, 'core.view_costs')
    from django.db.models import Sum
    from .models import StockBalance
    values = dict(StockBalance.objects.filter(company_id=company_id,product__kind='SIMPLE')
                  .values('location_id').annotate(total=Sum('value')).values_list('location_id','total'))
    total = sum(values.values(), Decimal(0))
    return [{'location': loc, 'value': values.get(loc.pk,Decimal(0))} for loc in locations], total


def owner_position(product, *, company_id=1, actor=None):
    """Informational owner totals; valuation of issues remains local to a depot."""
    _authorize_read(actor, company_id)
    from .services import quant
    balances = list(product.balances.filter(company_id=company_id))
    quantity = sum((b.quantity for b in balances), Decimal(0))
    value = sum((b.value for b in balances), Decimal(0))
    cost_rows = [b for b in balances if b.quantity > 0]
    if not cost_rows:
        cost_rows = [b for b in balances if b.quantity < 0]
    cost_quantity = sum((b.quantity for b in cost_rows), Decimal(0))
    if cost_quantity:
        average = quant(sum((b.value for b in cost_rows), Decimal(0)) / cost_quantity)
    else:
        latest = product.movements.filter(company_id=company_id).order_by('-pk').first()
        average = next((b.average_cost for b in balances if latest and b.location_id == latest.location_id), Decimal(0))
    return quantity, value, average


def kit_summary(product, *, company_id=1, actor=None):
    _authorize_read(actor, company_id)
    parts=list(product.components.select_related('component'))
    positions = {i.component_id: owner_position(i.component, company_id=company_id, actor=actor) for i in parts}
    available=max(0, min((int(positions[i.component_id][0]//i.quantity) for i in parts),default=0))
    cost=sum((positions[i.component_id][2]*i.quantity for i in parts),Decimal('0'))
    return parts,available,cost


def order_by_sku(rows):
    from django.db.models import Case, When, Value, DecimalField, IntegerField
    from django.db.models.functions import Cast
    # Numeric(60,0) covers the entire SKU field without integer overflow.
    rows = rows.annotate(sku_group=Case(When(sku__regex=r'^[0-9]+$', then=Value(0)), default=Value(1), output_field=IntegerField()),
        sku_number=Case(When(sku__regex=r'^[0-9]+$', then=Cast('sku', DecimalField(max_digits=60, decimal_places=0))), default=None))
    return rows.order_by('sku_group', 'sku_number', 'sku', 'pk')


def agro_catalog(actor, query):
    from django.core.exceptions import ValidationError
    from apps.products.pricing import agro_location
    from .models import StockLocation
    _authorize_read(actor, 2)
    locations = StockLocation.objects.all()
    retail = agro_location()
    location = retail or locations.filter(active=True).first() or locations.first()
    if query.get('location'):
        if not query['location'].isascii() or not query['location'].isdigit() or len(query['location']) > 18:
            raise ValidationError('Depósito inválido.')
        location = locations.filter(pk=query['location']).first()
        if location is None:
            raise ValidationError('Depósito inválido.')
    params = query.copy()
    params.setdefault('positive', '0')
    show_costs = actor.has_perm('core.view_costs')
    rows = _catalog_rows(params, location, company_id=2, include_value=show_costs)
    if params.get('kind') in {'SIMPLE', 'KIT'}:
        rows = rows.filter(kind=params['kind'])
    for field in ('brand', 'category'):
        raw = params.get(field)
        if raw:
            if not raw.isascii() or not raw.isdecimal() or len(raw) > 18:
                raise ValidationError('Filtro de catálogo inválido.')
            rows = rows.filter(**{field+'_id': raw})
    if params.get('unit'):
        rows = rows.filter(unit=params['unit'])
    return rows, location, locations, retail, show_costs


def price_agro_rows(products, location, retail):
    """Batch all component queries for one page or a bounded export."""
    from collections import defaultdict
    from apps.core.models import Company
    from apps.products.models import ProductComposition
    from apps.products.pricing import policy_price
    from .models import StockBalance
    costs = dict(StockBalance.objects.filter(company_id=2, location=retail,
        product_id__in=[p.pk for p in products]).values_list('product_id', 'average_cost')) if retail else {}
    markup = Company.objects.get(pk=2).default_markup
    components = defaultdict(list)
    for part in ProductComposition.objects.filter(kit_id__in=[p.pk for p in products if p.kind == 'KIT']):
        components[part.kit_id].append(part)
    ids = {c.component_id for parts in components.values() for c in parts}
    positions = {(b.product_id, b.location_id): b for b in StockBalance.objects.filter(
        company_id=2, product_id__in=ids, location__in=[location, retail])} if ids else {}
    for product in products:
        policy = next(iter(product._commercial_policies), None)
        values = {key:getattr(policy, key, None) for key in ('markup','fixed_sale_price')}
        price_cost = costs.get(product.pk, Decimal(0))
        parts = components[product.pk]
        if product.kind == 'KIT':
            local = [positions.get((part.component_id, location.pk)) for part in parts] if location else []
            product.stock_cost = sum((b.average_cost * c.quantity for b, c in zip(local, parts) if b), Decimal(0))
            if retail:
                price_cost = sum((b.average_cost * c.quantity for c in parts
                                  if (b := positions.get((c.component_id, retail.pk)))), Decimal(0))
        product.list_price = policy_price(values, price_cost, markup) if retail else None
