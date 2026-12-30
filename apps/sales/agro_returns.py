"""Partial returns use the original consumptions, never today's kit or average cost."""
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.commissions.agro import calculate
from apps.commissions.models import AgroPlan
from apps.core.services import audit
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockOperation
from apps.inventory.services import QTY, _apply, _check_stock_date, _fingerprint, domain_lock, number, quant
from apps.products.models import Product
from .corrections import snapshot
from .cost_corrections import cost_rows, record_revision
from .models import AgroReturn, GroupReview, Sale, SaleCorrection
from .services import CENT, check_agro_coverage
from .supply_postings import require_unposted
from .tax_access import require_agro_configuration
from .taxes import calculate_tax


def authorize(actor):
    require_agro_configuration(actor, 'core.view_sales', 'core.operate_sales', 'core.cancel_sales')


def manual_return_tax(sale):
    mode = sale.tax_snapshot.get('correction_mode')
    return mode == 'amount' or (mode != 'rate' and sale.tax_override is not None)


def return_tax(sale, manual_amount):
    terms = sale.tax_snapshot
    base = sale.revenue if terms.get('base_type') == 'REVENUE' else sale.products_amount - sale.discount
    if manual_return_tax(sale):
        return manual_amount, dict(terms, base_amount=str(base))
    if terms.get('correction_mode') == 'rate':
        amount = (base * Decimal(terms['rate']) / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        return amount, dict(terms, base_amount=str(base))
    return calculate_tax(sale)


def physical_parts(sale, item, quantity, cost):
    from .stock_origins import agro_issue_sources
    legs = list(sale.stock_operation.movements.order_by('pk'))
    sources = agro_issue_sources(sale, sale.stock_operation, legs)
    moves = [m for m in legs if sources[m.pk].item_id == item.pk]
    if not moves or any(m.operation_id != sale.stock_operation_id or m.company_id != 2
                        or m.location_id != sale.location_id or m.quantity >= 0 for m in moves):
        raise ValidationError('Consumo original indisponível ou incompatível.')
    parts = []
    weight = sum(-(m.value + m.cost_variance) for m in moves)
    assigned = cumulative = Decimal(0)
    for move in moves:
        units = number(-move.quantity * quantity / item.quantity, QTY)
        cumulative += -(move.value + move.cost_variance) if weight else 1
        target = quant(cost * cumulative / (weight or len(moves)))
        parts.append((move, units, target - assigned))
        assigned = target
    return parts


@transaction.atomic
def process(*, actor, sale_id, item_id, key, quantity, amount, manual_tax, reason, revision, approval=None):
    authorize(actor)
    domain_lock()
    sale = Sale.objects.select_for_update().filter(company_id=2, pk=sale_id, status='CONFIRMED').first()
    if not sale:
        raise ValidationError('Venda indisponível no contexto da Agro.')
    quantity = number(quantity, QTY)
    amount = number(amount, CENT)
    reason = reason.strip()
    if not reason or len(reason) > 450:
        raise ValidationError('Informe o motivo em até 450 caracteres.')
    fingerprint = _fingerprint([actor.pk, sale.pk, item_id, quantity, amount, manual_tax, reason, revision])
    prior = AgroReturn.objects.select_related('operation').filter(key=key).first()
    if prior:
        if approval and prior.operation.fingerprint == fingerprint:
            return prior
        raise ValidationError('Envio já utilizado. Reabra a venda.')
    if sale.revision != revision:
        raise ValidationError('A venda mudou. Reabra a devolução.')
    if GroupReview.objects.filter(sale=sale, successor=None, decision='INTERNAL').exists():
        raise ValidationError('Venda interna exige revisão do fornecimento entre empresas.')
    check_agro_coverage(sale)
    require_unposted(match__origin__consumption__item__sale=sale)
    item = sale.items.filter(company_id=2, pk=item_id).first()
    if not item:
        raise ValidationError('Item inválido para esta venda.')
    previous = AgroReturn.objects.filter(item__sale=sale, operation__reversal=None)
    returned = previous.filter(item=item).aggregate(q=Sum('quantity'), cost=Sum('cost'))
    used = returned['q'] or 0
    remaining = item.quantity - used
    if quantity > remaining:
        raise ValidationError('Quantidade superior ao saldo do item.')
    final = False
    if quantity == remaining:
        others = sale.items.exclude(pk=item.pk).aggregate(q=Sum('quantity'))['q'] or 0
        already = previous.exclude(item=item).aggregate(q=Sum('quantity'))['q'] or 0
        final = others == already
    if final and amount != sale.products_amount - sale.discount:
        raise ValidationError('Para devolver o saldo final, informe o valor líquido restante dos produtos.')
    if (not final and amount >= sale.products_amount - sale.discount) or amount > sale.revenue:
        raise ValidationError('O valor deve preservar saldo de produtos e receita não negativa.')
    title = FinancialTitle.objects.select_for_update().filter(company_id=2, sale=sale).first()
    if title and title.operations.filter(kind='SETTLEMENT', date__gt=timezone.localdate(), reversal__isnull=True).exists():
        raise ValidationError('Estorne a baixa futura antes de devolver produtos.')
    original = cost_rows(sale)
    updated = [dict(row) for row in original]
    row = next(r for r in updated if r['id'] == item.pk)
    allocated = returned['cost'] or 0
    line = Decimal(row['cmv'])
    cost = quant((line + allocated) * (used + quantity) / item.quantity) - allocated
    row.update(cmv=str(line - cost), quantity=str(remaining - quantity))
    parts = physical_parts(sale, item, quantity, cost)
    before = snapshot(sale)
    old_cmv, old_tax, old_commission = sale.effective_cmv, sale.tax_amount, sale.commission
    sale.products_amount -= amount
    if manual_return_tax(sale):
        if manual_tax is None or number(manual_tax, CENT, zero=True) > old_tax:
            raise ValidationError('Informe a redução de imposto entre zero e o imposto atual.')
    elif manual_tax is not None:
        raise ValidationError('A venda usa regra tributária. Deixe o ajuste manual vazio.')
    sale.tax_amount, sale.tax_snapshot = return_tax(sale, old_tax - (manual_tax or 0))
    tax = old_tax - sale.tax_amount
    if tax < 0:
        raise ValidationError('A regra tributária mudou. Confira o imposto antes da devolução.')
    sale.cmv_adjustment -= cost
    plan = AgroPlan.objects.select_related('rule').filter(sale=sale).first()
    if plan:
        sale.commission = calculate(sale, plan.contract)
    face = sale.products_amount - sale.discount + sale.shipping_received
    summary = dict(final=final, revenue=str(sale.revenue), tax=str(tax), cost=str(cost), amount=str(amount),
                   net_tax=str(sale.tax_amount), net_cost=str(sale.effective_cmv),
                   commission=str(sale.commission), previous_commission=str(old_commission),
                   title_revision=title.revision if title else None,
                   settled=str(title.settled if title else 0), title=title.pk if title else None,
                   credit=str(title.credit_for(face) if title else 0),
                   remaining=str(max(0, face-title.settled) if title else 0),
                   net=str(face), day=str(timezone.localdate()), key=str(key), fingerprint=fingerprint)
    digest = _fingerprint(summary)
    if not approval:
        return summary, digest
    if approval != digest:
        raise ValidationError('Valores alterados. Confira uma nova prévia.')

    products = {p.pk: p for p in Product.objects.select_for_update().filter(
        pk__in=[m.product_id for m, _, _ in parts]).order_by('pk')}
    today = timezone.localdate()
    _check_stock_date(today, products.values(), company_id=2)
    op = StockOperation.objects.create(company_id=2, key=key, fingerprint=fingerprint, actor=actor,
        kind='PARTIAL_RETURN', date=today, reason=reason)
    legs = []
    for move, units, value in parts:
        entry = _apply(op, products[move.product_id], sale.location, units, value)
        legs.append(dict(issue=move.pk, receipt=entry.pk, quantity=str(units), cost=str(value)))
    sale.cmv_adjustment += cost
    revision_row = record_revision(sale, actor, uuid4(), reason, {'items': original, 'total': str(old_cmv)},
                                   {'items': updated, 'total': str(old_cmv-cost)}, refresh=False)
    correction = save_change(actor, sale, before, reason, 'RETURN')
    result = AgroReturn.objects.create(key=key, item=item, operation=op, title=title, quantity=quantity,
        amount=amount, cost=cost, tax=tax, correction=correction, cost_revision=revision_row, legs=legs)
    if title:
        title.revision += 1
        title.save(update_fields=['revision'])
    audit(actor, result, 'agro_partial_return', before, dict(summary, sale=sale.pk, operation=op.pk))
    return result


def save_change(actor, sale, before, reason, trigger):
    after = dict(snapshot(sale), commission_trigger=trigger)
    correction = SaleCorrection.objects.create(company_id=2, sale=sale, before_revision=sale.revision,
        actor=actor, reason=reason, before=before, after=after)
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('mvet.sale_correction', %s, true)", [str(correction.key)])
        sale.revision += 1
        sale.save(update_fields=['products_amount', 'tax_amount', 'tax_snapshot', 'commission', 'revision'])
        cursor.execute("SELECT set_config('mvet.sale_correction', '', true)")
    from apps.commissions.agro_obligations import reconcile_sale
    reconcile_sale(sale, actor, reason)
    return correction


@transaction.atomic
def undo(actor, sale_id, return_id, revision, reason):
    authorize(actor)
    domain_lock()
    sale = Sale.objects.select_for_update().filter(company_id=2, pk=sale_id, status='CONFIRMED').first()
    reason = reason.strip()
    if not sale or sale.revision != revision or not reason or len(reason) > 450:
        raise ValidationError('Reabra a venda e informe o motivo do estorno.')
    row = AgroReturn.objects.filter(item__sale=sale, operation__reversal=None).order_by('-pk').first()
    if not row or row.pk != return_id:
        raise ValidationError('Estorne primeiro a última devolução ativa.')
    check_agro_coverage(sale)
    require_unposted(match__origin__consumption__item__sale=sale)
    if GroupReview.objects.filter(sale=sale, successor=None, decision='INTERNAL').exists():
        raise ValidationError('Confira a venda interna antes do estorno.')
    title = FinancialTitle.objects.select_for_update().filter(company_id=2, sale=sale).first()
    if title and title.refunded:
        raise ValidationError('Estorne o reembolso antes da devolução.')
    moves = list(row.operation.movements.order_by('-pk'))
    products = {p.pk: p for p in Product.objects.select_for_update().filter(
        pk__in=[m.product_id for m in moves]).order_by('pk')}
    for product in products.values():
        if product.movements.filter(company_id=2, pk__gt=max(
                m.pk for m in moves if m.product_id == product.pk),
                operation__reversal=None).exclude(operation__kind='REVERSAL').exists():
            raise ValidationError('Há movimentação posterior do produto. Confira o estoque antes do estorno.')
    today = timezone.localdate()
    _check_stock_date(today, products.values(), company_id=2)
    op = StockOperation.objects.create(company_id=2, actor=actor, date=today, reason=reason,
        kind='REVERSAL', reversal_of=row.operation, fingerprint=_fingerprint(['undo_return', row.pk]))
    for m in moves:
        _apply(op, products[m.product_id], sale.location, -m.quantity, -(m.value+m.cost_variance),
               variance_override=-m.cost_variance, local_average_override=m.before_local_average,
               unit_cost=m.unit_cost)
    before = snapshot(sale)
    original = cost_rows(sale)
    restored = [dict(r) for r in original]
    line = next(r for r in restored if r['id'] == row.item_id)
    line.update(quantity=str(Decimal(line['quantity']) + row.quantity), cmv=str(Decimal(line['cmv']) + row.cost))
    record_revision(sale, actor, uuid4(), reason, {'items': original, 'total': str(sale.effective_cmv)},
                    {'items': restored, 'total': str(sale.effective_cmv+row.cost)}, refresh=False)
    sale.products_amount += row.amount
    sale.tax_amount, sale.tax_snapshot = return_tax(sale, sale.tax_amount + row.tax)
    if hasattr(sale, 'agro_plan'):
        sale.commission = calculate(sale, sale.agro_plan.contract)
    change = save_change(actor, sale, before, reason, 'RETURN_UNDO')
    if title and not row.title_id:
        from apps.finance.editing import snapshot as title_snapshot, save_revision
        previous = title_snapshot(title)
        title.amount += row.amount
        save_revision(title, actor, reason, previous, ['amount', 'revision'])
    elif title:
        title.revision += 1
        title.save(update_fields=['revision'])
    audit(actor, row, 'undo_agro_return', before, dict(change.after, operation=op.pk, reason=reason))
