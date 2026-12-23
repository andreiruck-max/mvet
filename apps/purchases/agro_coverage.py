"""Regularização do saldo negativo pela NF de fornecimento, no depósito da saída."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import F, Sum

from apps.core.services import audit
from apps.inventory.models import StockBalance, StockMovement
from apps.inventory.services import quant
from apps.sales.models import AgroCoverage, AgroReturn, Sale, SaleConsumption
from apps.sales.supply_postings import revise


def outstanding(product, location, deficit):
    # Only movements in the current negative balance can supply the open quantity.
    movements = StockMovement.objects.filter(company_id=2, product=product, location=location)
    boundary = movements.filter(operation__reversal__isnull=True, operation__reversal_of__isnull=True,
                                local_before_quantity__gte=0).order_by('-pk').first()
    if not boundary:
        raise ValidationError(f'{product.sku}: saldo sem origem rastreável no depósito.')
    issues = SaleConsumption.objects.filter(
        company_id=2, item__sale__status='CONFIRMED', item__sale__company_id=2,
        movement__pk__gte=boundary.pk, movement__product=product, movement__location=location,
        movement__operation_id=F('item__sale__stock_operation_id'), movement__operation__kind='SALE_OUT',
    ).select_related('movement', 'item__sale').order_by('-movement_id')
    covered = dict(AgroCoverage.objects.filter(
        consumption__in=issues, transfer__incoming__reversal__isnull=True,
    ).values('consumption_id').annotate(total=Sum('quantity')).values_list('consumption_id', 'total'))
    returned = {}
    for legs in AgroReturn.objects.filter(operation__reversal=None, item_id__in=issues.values('item_id')).values_list('legs', flat=True):
        for leg in legs:
            pk = leg['issue']
            returned[pk] = returned.get(pk, 0) + Decimal(leg['quantity'])
    # Earlier receipts absorb older shortages first. Keep only the remaining suffix.
    pending = []
    for issue in issues:
        move = issue.movement
        if move.local_before_quantity is None:
            break
        available = -move.quantity - max(move.local_before_quantity, 0) - covered.get(issue.pk, 0) - returned.get(move.pk, 0)
        if available > 0:
            take = min(deficit, available)
            pending.append((issue, take))
            deficit -= take
            if not deficit:
                return reversed(pending)
    raise ValidationError(f'{product.sku}: não foi possível identificar todas as vendas em aberto.')


def plan(product, location, quantity, value):
    balance = StockBalance.objects.select_for_update().filter(
        company_id=2, product=product, location=location, quantity__lt=0).first()
    if not balance:
        return []
    deficit = -balance.quantity
    covered = min(deficit, quantity)
    # Mirror _apply. Only the residual above zero remains in inventory at invoice cost.
    provisional = -balance.value - quant((deficit - covered) * balance.average_cost)
    documented = value - quant((quantity - covered) * (value / quantity))
    rows = []
    assigned = old = new = Decimal(0)
    for issue, available in outstanding(product, location, deficit):
        take = min(available, covered - assigned)
        assigned += take
        next_old = quant(provisional * assigned / covered)
        next_new = quant(documented * assigned / covered)
        sale = issue.item.sale
        rows.append(dict(consumption=issue.pk, sale=sale.pk, revision=sale.revision,
                         item=issue.item_id, number=sale.invoice_number, series=sale.invoice_series,
                         date=sale.date, sku=product.sku, product=product.pk, quantity=take,
                         provisional=next_old-old, documented=next_new-new,
                         delta=(next_new-new)-(next_old-old)))
        old, new = next_old, next_new
        if assigned == covered:
            break
    return rows


def apply_coverage(actor, transfer, rows):
    for row in rows:
        sale = Sale.objects.select_for_update().get(pk=row['sale'], company_id=2, status='CONFIRMED')
        revision = revise(sale, row['item'], row['delta'], actor,
                          f"NF Mercadovet {transfer.document.access_key} · saída {row['consumption']}")
        AgroCoverage.objects.create(transfer=transfer, consumption_id=row['consumption'],
                                    quantity=row['quantity'], provisional=row['provisional'],
                                    documented=row['documented'], revision=revision)
    if rows:
        audit(actor, transfer, 'agro_cover_sales', after={
            'document': transfer.document_id, 'coverages': list(transfer.coverages.values_list('pk', flat=True)),
            'difference': str(sum(row['delta'] for row in rows))})


def undo_coverage(actor, transfer, reason):
    links = list(transfer.coverages.select_related('consumption__item').order_by('-pk'))
    for link in links:
        item = link.consumption.item
        sale = Sale.objects.select_for_update().get(pk=item.sale_id, company_id=2, status='CONFIRMED')
        revise(sale, item.pk, -link.difference, actor,
               f'Estorno NF Mercadovet {transfer.document.access_key} · vínculo {link.pk} · {reason}')
    if links:
        audit(actor, transfer, 'agro_reverse_coverage', after={
            'document': transfer.document_id, 'coverages': [link.pk for link in links], 'reason': reason})
