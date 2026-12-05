"""Atomic settlement of a documented sale shortage at a shared location."""
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.access import master
from apps.core.services import audit
from apps.inventory.models import StockMovement, StockOperation
from apps.inventory.services import _apply, _value_out, domain_lock, quant
from apps.products.models import Product
from .cost_corrections import cost_rows, record_revision
from .models import Sale, SupplyInvoiceMatch, SupplyPosting
from .supply import allocation_owner
from .supply_invoices import preview_invoice


def require_unposted(**filters):
    if SupplyPosting.objects.filter(reversal_of__isnull=True, reversal__isnull=True, **filters).exists():
        raise ValidationError('Estorne a regularização do fornecimento antes desta alteração.')


def revise(sale, item_id, delta, actor, reason):
    if not delta:
        return None
    rows = cost_rows(sale)
    updated = []
    for row in rows:
        if row['id'] == item_id:
            total = Decimal(row['cmv']) + delta
            if total < 0:
                raise ValidationError('O ajuste excede o CMV da linha de venda.')
            row = dict(row, cmv=str(total), unit_cost=str(quant(total / Decimal(row['quantity']))))
        updated.append(row)
    before = dict(items=rows, total=str(sale.effective_cmv))
    after = dict(items=updated, total=str(sale.effective_cmv + delta))
    return record_revision(sale, actor, uuid4(), reason, before, after)


@transaction.atomic
def settle(actor, sale_id, match_id, *, reverse=False, reason=''):
    master(actor)
    buyer = allocation_owner(actor)
    domain_lock()
    match = get_object_or_404(SupplyInvoiceMatch.objects.select_related('origin__supplier', 'origin__movement__location'),
                              pk=match_id, origin__consumption__company_id=buyer, origin__consumption__item__sale_id=sale_id)
    sale = Sale.objects.select_for_update().get(pk=sale_id, company_id=buyer)
    original = match.postings.filter(reversal_of__isnull=True).first()
    if reverse:
        if not original or not reason.strip() or len(reason) > 180:
            raise ValidationError('Informe a regularização e o motivo do estorno.')
        if hasattr(original, 'reversal'):
            return original.reversal
    elif original:
        if hasattr(original, 'reversal'):
            raise ValidationError('Regularização estornada. Estorne o vínculo e faça nova conferência.')
        return original
    origin = match.origin
    supplier = origin.supplier
    movement = origin.movement
    product = Product.objects.select_for_update().get(pk=movement.product_id)
    today = timezone.localdate()
    if sale.status != 'CONFIRMED' or sale.stock_operation_id != movement.operation_id:
        raise ValidationError('A saída desta venda já foi estornada.')
    if not reverse:
        if hasattr(match, 'release') or not supplier.active:
            raise ValidationError('O vínculo e a empresa fornecedora precisam estar ativos.')
        result = preview_invoice(actor=actor, sale_id=sale_id, allocation_id=origin.pk,
            access_key=match.access_key, position=match.position, quantity=match.quantity, _reserved_match=match)
        purchase = result['purchase']
        if (purchase.pk, purchase.revision, result['documented'], result['provisional']) != (
                match.purchase_id, match.purchase_revision, match.documented, match.provisional):
            raise ValidationError('A NF mudou. Estorne o vínculo e refaça a conferência.')
        if sale.cost_revisions.filter(supply_posting__isnull=True).exists():
            raise ValidationError('Venda com revisão manual de CMV exige conciliação do custo já apropriado.')
        if today < max(purchase.date, supplier.cutover_date, sale.company.cutover_date):
            raise ValidationError('A data de regularização precede a nota ou o corte da empresa.')
    ledger = product.movements.filter(company_id__in=[buyer, supplier.pk])
    if ledger.filter(operation__date__gt=today).exists():
        raise ValidationError('Há movimento posterior à data da regularização.')
    description = f'Fornecimento NF {match.access_key}, linha {match.position}, vínculo {match.pk}'
    def operation(owner, kind, source=None):
        return StockOperation.objects.create(company_id=owner, kind=kind, date=today, actor=actor,
            reason=(reason.strip() + ' · ' if reverse else '') + description,
            fingerprint=str(match.key), reversal_of=source)
    delta = match.documented - match.provisional
    if reverse:
        legs = []
        for prior in (original.incoming, original.outgoing):
            later = ledger.filter(company_id=prior.company_id, pk__gt=prior.pk, operation__reversal__isnull=True
                                  ).exclude(operation__kind='REVERSAL')
            if later.exists():
                raise ValidationError('Há movimento posterior. Estorne os movimentos posteriores primeiro.')
            op = operation(prior.company_id, 'REVERSAL', prior.operation)
            legs.append(_apply(op, product, movement.location, -prior.quantity, -(prior.value + prior.cost_variance),
                               variance_override=-prior.cost_variance, local_average_override=prior.before_local_average,
                               average_override=prior.before_average, unit_cost=prior.unit_cost))
        incoming, outgoing = legs
        delta = -delta
    else:
        value = _value_out(product, match.quantity, movement.location, company_id=supplier.pk)
        outgoing = _apply(operation(supplier.pk, 'SUPPLY_ISSUE'), product, movement.location, -match.quantity, -value)
        incoming = _apply(operation(buyer, 'SUPPLY_RECEIPT'), product, movement.location, match.quantity, match.documented)
        if incoming.cost_variance != delta:
            raise ValidationError('A variância do estoque diverge do ajuste da venda. Concilie as reposições intermediárias.')
    revision = revise(sale, origin.consumption.item_id, delta, actor, description if not reverse else 'Estorno · '+description)
    posting = SupplyPosting.objects.create(match=match, incoming=incoming, outgoing=outgoing, revision=revision,
                                           reversal_of=original if reverse else None)
    audit(actor, posting, 'reverse_supply_transfer' if reverse else 'post_supply_transfer',
          after={'sale':sale.pk, 'delta':str(delta), 'reason':reason})
    return posting


@transaction.atomic
def book_invoice_payables(actor, sale_id, match_id):
    """Recognize the whole supplier invoice once its fiscal lines are posted."""
    from apps.finance.services import _book_purchase_installments
    from apps.purchases.services import validate_schedule
    from apps.integrations.models import PurchaseInvoiceImport
    from django.db.models import Sum

    master(actor)
    buyer = allocation_owner(actor)
    domain_lock()
    match = get_object_or_404(
        SupplyInvoiceMatch, pk=match_id, origin__consumption__item__sale_id=sale_id,
        purchase__company_id=buyer, origin__consumption__company_id=buyer,
        release__isnull=True, postings__reversal_of__isnull=True, postings__reversal__isnull=True,
        postings__isnull=False,
    )
    result = preview_invoice(actor=actor, sale_id=sale_id, allocation_id=match.origin_id,
                             access_key=match.access_key, position=match.position,
                             quantity=match.quantity, _reserved_match=match)
    purchase = result['purchase']
    if purchase.pk != match.purchase_id or purchase.revision != match.purchase_revision:
        raise ValidationError('A compra mudou desde a regularização.')
    invoice = PurchaseInvoiceImport.objects.get(purchase=purchase, access_key=match.access_key)
    expected = {pos: Decimal(row['quantity']) for pos, row in enumerate(invoice.approved_source['items'], 1)}
    posted = SupplyInvoiceMatch.objects.filter(
        purchase=purchase, purchase_revision=purchase.revision, access_key=match.access_key,
        release__isnull=True, postings__isnull=False, postings__reversal_of__isnull=True,
        postings__reversal__isnull=True,
    )
    totals = dict(posted.values('position').annotate(total=Sum('quantity')).values_list('position', 'total'))
    if totals != expected or purchase.items.count() != len(expected) or purchase.items.filter(moves_stock=False).exists():
        raise ValidationError('Regularize todas as linhas e quantidades da NF antes de lançar as parcelas.')
    validate_schedule(purchase)
    if not purchase.installments.exists():
        raise ValidationError('Informe as parcelas da NF.')
    created = _book_purchase_installments(purchase, actor)
    if created:
        audit(actor, purchase, 'book_supply_payables', after={'titles': created, 'access_key': match.access_key})
