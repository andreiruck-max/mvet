"""Buyer-scoped verification of one fiscal line against an identified sale shortage."""
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Sum
from django.shortcuts import get_object_or_404

from apps.accounts.company_access import has_company_permission
from apps.integrations.models import PurchaseInvoiceImport
from apps.inventory.services import domain_lock, number, quant, QTY
from apps.purchases.services import normalized_document
from .models import SaleSupplyAllocation, SupplyInvoiceMatch
from .supply import allocation_owner, suppliers_for


def can_review_costs(actor, owner):
    return all(has_company_permission(actor, owner, code) for code in ('core.operate_purchases', 'core.view_costs'))


def origin_for_review(actor, sale_id, allocation_id):
    owner = allocation_owner(actor)
    if not can_review_costs(actor, owner):
        raise PermissionDenied
    return get_object_or_404(
        SaleSupplyAllocation.objects.select_related('supplier', 'movement__location', 'movement__product',
                                                    'consumption__movement', 'consumption__item__sale__company'),
        pk=allocation_id, consumption__company_id=owner, consumption__item__sale_id=sale_id,
        supplier__in=suppliers_for(actor, owner), reversal_of__isnull=True, reversal__isnull=True,
        consumption__item__sale__status='CONFIRMED', movement__operation_id=F('consumption__item__sale__stock_operation_id'),
    )


@transaction.atomic
def preview_invoice(*, actor, sale_id, allocation_id, access_key, position, quantity, _reserved_match=None):
    domain_lock()
    origin = origin_for_review(actor, sale_id, allocation_id)
    quantity = number(quantity, QTY)
    if quantity > origin.quantity:
        raise ValidationError('A quantidade excede a origem identificada.')
    sale = origin.consumption.item.sale
    unavailable = 'NF-e indisponível para esta compradora e fornecedora.'
    invoice = (PurchaseInvoiceImport.objects.select_related('purchase__supplier', 'connection')
               .filter(connection__company_id=sale.company_id, connection__issuer=sale.company.cnpj, access_key=access_key,
                       purchase__company_id=sale.company_id, purchase__source='bling', purchase__status='DRAFT',
                       buyer_check=PurchaseInvoiceImport.BuyerCheck.MATCH, error='', discrepancy=False, rejected=False).first())
    if invoice is None or not origin.supplier.cnpj:
        raise ValidationError(unavailable)
    source = invoice.approved_source
    issuer = invoice.access_key[6:20]
    seller = source.get('xml_supplier_cnpj') if issuer == invoice.connection.issuer else issuer
    if seller != origin.supplier.cnpj or source.get('key') != access_key or source != invoice.source:
        raise ValidationError(unavailable)
    purchase = invoice.purchase
    clean_cnpj = str.maketrans('', '', './- ')
    if (purchase.supplier.document.translate(clean_cnpj) != seller or
            purchase.supplier_document_snapshot.translate(clean_cnpj) not in ('', seller)):
        raise ValidationError(unavailable)
    if (purchase.document != normalized_document(invoice.number) or purchase.series != normalized_document(invoice.series)
            or purchase.date != invoice.issued_on or purchase.location_id != origin.movement.location_id):
        raise ValidationError('Documento, data ou depósito do rascunho diverge da conferência do fornecimento.')
    fiscal = source.get('fiscal') or {}
    if not fiscal or fiscal['issues'] or Decimal(fiscal['difference']) or purchase.acquisition_kind != 'NORMAL':
        raise ValidationError('A conferência exige a composição fiscal conciliada da NF-e de aquisição.')
    rows = source.get('items') or []
    if not isinstance(position, int) or not 1 <= position <= len(rows):
        raise ValidationError('Informe a posição de uma linha existente na conferência da NF-e.')
    row = rows[position - 1]
    evidence = row.get('fiscal_components')
    if not evidence or row['code'] != origin.movement.product.sku:
        raise ValidationError('O SKU fiscal da linha precisa corresponder ao componente da saída.')
    # The accepted projection is in XML order. An older draft without a preserved
    # fiscal line number can be matched only when its evidence identifies a unique line.
    if not evidence.get('xml_line_number'):
        match_fields = ('code', 'quantity', 'price', 'discount', 'fiscal_components')
        if sum(all(r.get(field) == row.get(field) for field in match_fields) for r in rows) != 1:
            raise ValidationError('O XML histórico não distingue esta linha das demais para o mesmo SKU.')
    lines = list(purchase.items.filter(company_id=sale.company_id, moves_stock=True, product_id=origin.movement.product_id,
                 sku_snapshot=row['code'], quantity=Decimal(row['quantity']), unit_cost=Decimal(row['price']),
                 discount=Decimal(row['discount']), fiscal_components=evidence)[:2])
    if len(lines) != 1:
        raise ValidationError('A linha fiscal precisa corresponder a um único item conferido no rascunho.')
    line = lines[0]
    if quantity > line.quantity:
        raise ValidationError('A quantidade excede a linha da NF-e.')
    matches = SupplyInvoiceMatch.objects.filter(release__isnull=True)
    if _reserved_match is not None:
        matches = matches.exclude(pk=_reserved_match.pk)
    origin_used = matches.filter(origin=origin).aggregate(total=Sum('quantity'))['total'] or Decimal(0)
    line_used = matches.filter(access_key=access_key, position=position).aggregate(total=Sum('quantity'))['total'] or Decimal(0)
    origin_remaining = origin.quantity - origin_used
    line_remaining = line.quantity - line_used
    if quantity > min(origin_remaining, line_remaining):
        raise ValidationError(f'Quantidade maior que o saldo documental. Origem: {origin_remaining:.4f}. '
                              f'Linha da NF: {line_remaining:.4f}.')
    original = origin.consumption.movement
    provisional = quant((original.value + original.cost_variance) * quantity / original.quantity)
    documented = quant(line.allocated_total * quantity / line.quantity)
    return dict(origin_remaining=origin_remaining, line_remaining=line_remaining, origin=origin, purchase=purchase, line=line, position=position, quantity=quantity,
                competence=sale.date, issued_on=invoice.issued_on, provisional=provisional,
                documented=documented, adjustment=documented - provisional, manual_revision=sale.cost_revisions.exists())
