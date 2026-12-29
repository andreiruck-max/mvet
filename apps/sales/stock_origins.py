from collections import Counter

from apps.inventory.models import StockOperation
from .models import SaleConsumption, SaleMovementOrigin


def movement_origins(sale, operation_id, movements):
    """Map each physical leg to the immutable consumption of the original sale item."""
    originals = list(SaleConsumption.objects.filter(
        company_id=sale.company_id, item__sale_id=sale.pk, item__company_id=sale.company_id,
        movement__company_id=sale.company_id,
    ).select_related('movement', 'item'))
    if not originals:
        return {}
    roots = {source.movement.operation_id for source in originals}
    if len(roots) != 1:
        return {}
    root_id, = roots
    if operation_id == root_id:
        return {source.movement_id: source for source in originals}

    by_id = {source.pk: source for source in originals}
    known = {movement_id: by_id[source_id] for movement_id, source_id in
             SaleMovementOrigin.objects.filter(operation_id=operation_id, consumption_id__in=by_id)
             .values_list('movement_id', 'consumption_id')}
    missing = [movement for movement in movements if movement.pk not in known]
    if not missing:
        return known

    # Before source links existed, only the immutable reversal chain and a unique
    # matching leg can establish the item. Identical legacy legs stay unassigned.
    ancestor = operation_id
    expected_kind = 'SALE_OUT' if missing[0].quantity < 0 else 'SALE_RETURN'
    while ancestor != root_id:
        parent = (StockOperation.objects.filter(pk=ancestor, company_id=sale.company_id,
                  kind=expected_kind).values_list('reversal_of_id', flat=True).first())
        if parent is None or parent >= ancestor:
            return known
        ancestor = parent
        expected_kind = 'SALE_RETURN' if expected_kind == 'SALE_OUT' else 'SALE_OUT'
    if expected_kind != 'SALE_OUT':
        return known

    def signature(movement):
        return movement.product_id, abs(movement.quantity), movement.unit_cost

    remaining_ids = set(by_id) - {source.pk for source in known.values()}
    candidates = [by_id[pk] for pk in remaining_ids]
    original_counts = Counter(signature(source.movement) for source in candidates)
    missing_counts = Counter(signature(movement) for movement in missing)
    unique = {signature(source.movement): source for source in candidates if original_counts[signature(source.movement)] == 1}
    for movement in missing:
        key = signature(movement)
        if missing_counts[key] == 1 and key in unique:
            known[movement.pk] = unique[key]
    return known


def record_origins(operation, pairs):
    SaleMovementOrigin.objects.bulk_create([
        SaleMovementOrigin(operation=operation, movement=movement, consumption=source)
        for movement, source in pairs if source is not None
    ])


def agro_issue_sources(sale, operation, movements):
    """Validate a one-to-one match to the historical components before reversing stock."""
    from django.core.exceptions import ValidationError
    sources = movement_origins(sale, operation.pk, movements)
    expected = set(SaleConsumption.objects.filter(item__sale=sale).values_list('pk', flat=True))
    if (sale.company_id != 2 or operation.company_id != 2 or not expected
            or len(movements) != len(expected) or {c.pk for c in sources.values()} != expected
            or any(m.company_id != 2 or m.location_id != sale.location_id or m.pk not in sources
                   or m.product_id != sources[m.pk].movement.product_id
                   or abs(m.quantity) != -sources[m.pk].movement.quantity for m in movements)):
        raise ValidationError('A movimentação não corresponde aos consumos históricos da Agro.')
    return sources
