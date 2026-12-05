"""Documentary matching of quantities before an ownership transfer."""
from uuid import uuid4
from decimal import Decimal

from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404

from apps.core.services import audit
from apps.inventory.services import domain_lock
from .models import SupplyInvoiceMatch, SupplyInvoiceRelease
from .supply import allocation_owner, suppliers_for
from .supply_invoices import can_review_costs, preview_invoice


def match_token(actor, result, access_key):
    return signing.dumps(dict(key=str(uuid4()), actor=actor.pk, origin=result['origin'].pk, access_key=access_key,
                              position=result['position'], quantity=str(result['quantity']), purchase=result['purchase'].pk,
                              revision=result['purchase'].revision, documented=str(result['documented']),
                              provisional=str(result['provisional'])), salt='sale.invoice.match')


@transaction.atomic
def confirm_match(actor, sale_id, allocation_id, token):
    owner = allocation_owner(actor)
    if not can_review_costs(actor, owner):
        raise PermissionDenied
    try:
        data = signing.loads(token, salt='sale.invoice.match')
    except signing.BadSignature:
        raise ValidationError('Calcule a prévia novamente.') from None
    if (data['actor'], data['origin']) != (actor.pk, allocation_id):
        raise PermissionDenied
    domain_lock()
    prior = SupplyInvoiceMatch.objects.filter(key=data['key'], origin__consumption__company_id=owner,
        origin__consumption__item__sale_id=sale_id, origin__supplier__in=suppliers_for(actor, owner)).first()
    if prior:
        return prior
    qty = Decimal(data['quantity'])
    result = preview_invoice(actor=actor, sale_id=sale_id, allocation_id=allocation_id,
                             access_key=data['access_key'], position=data['position'], quantity=qty)
    purchase, origin = result['purchase'], result['origin']
    if (purchase.pk, purchase.revision, result['documented'], result['provisional']) != (
            data['purchase'], data['revision'], Decimal(data['documented']), Decimal(data['provisional'])):
        raise ValidationError('A conferência mudou. Calcule a prévia novamente.')
    active = SupplyInvoiceMatch.objects.filter(release__isnull=True)
    line = active.filter(access_key=data['access_key'], position=data['position'])
    for rows, limit in ((line, result['line'].quantity), (active.filter(origin=origin), origin.quantity)):
        used = rows.aggregate(total=Sum('quantity'))['total'] or 0
        if qty > limit - used:
            raise ValidationError('Quantidade maior que o saldo documental disponível na origem ou na linha fiscal.')
    match = SupplyInvoiceMatch.objects.create(key=data['key'], origin=origin, purchase=purchase,
        purchase_revision=purchase.revision, access_key=data['access_key'], position=data['position'], quantity=qty,
        provisional=result['provisional'], documented=result['documented'], actor=actor)
    audit(actor, match, 'match_supply_invoice', after={'sale':sale_id, 'quantity':str(qty)})
    return match


@transaction.atomic
def release_match(actor, sale_id, match_id, reason):
    owner = allocation_owner(actor)
    if not can_review_costs(actor, owner):
        raise PermissionDenied
    reason = reason.strip()
    if not reason or len(reason) > 180:
        raise ValidationError('Informe o motivo do estorno em até 180 caracteres.')
    domain_lock()
    match = get_object_or_404(SupplyInvoiceMatch, pk=match_id, origin__consumption__item__sale_id=sale_id,
                              origin__consumption__company_id=owner, origin__supplier__in=suppliers_for(actor, owner))
    release, created = SupplyInvoiceRelease.objects.get_or_create(match=match, defaults=dict(actor=actor, reason=reason))
    if created:
        audit(actor, release, 'release_supply_invoice', after={'match':match.pk, 'reason':reason})
    return release
