from decimal import Decimal
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.db.models.functions import Trim, Lower

from apps.accounts.company_access import has_company_permission
from apps.accounts.company_context import resolve_scope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.core.services import audit
from apps.inventory.services import domain_lock, number, QTY
from .models import Sale, SaleMovementOrigin, SaleSupplyAllocation
from .selectors import sale_shortfalls
from .stock_origins import movement_origins


def allocation_owner(actor):
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        raise PermissionDenied
    scope = getattr(actor, '_mvet_company_scope', None) or resolve_scope(actor, '1')
    owner = scope.require_operation()
    if not all(has_company_permission(actor, owner, 'core.' + perm)
               for perm in ('view_sales', 'view_stock', 'allocate_sale_origin')):
        raise PermissionDenied
    return owner


def suppliers_for(actor, owner):
    companies = Company.objects.exclude(pk=owner)
    if actor.is_superuser:
        return companies.order_by('name')
    grants = UserCompanyAccess.objects.filter(user=actor, active=True, company__active=True,
                                              rules__contains={'core.view_stock': True})
    return companies.filter(pk__in=grants.values('company_id')).order_by('name')


def _identity(key, reference):
    try:
        key = UUID(str(key))
    except (TypeError, ValueError):
        raise ValidationError('Identificador de envio inválido.')
    reference = (reference or '').strip()
    if not reference or len(reference) > 180:
        raise ValidationError('Informe a referência ou o motivo em até 180 caracteres.')
    return key, reference


@transaction.atomic
def allocate_supply(*, actor, sale_id, movement_id, supplier_id, quantity, reference, key):
    owner = allocation_owner(actor)
    if not suppliers_for(actor, owner).filter(pk=supplier_id).exists():
        raise PermissionDenied
    key, reference = _identity(key, reference)
    number(quantity, QTY)
    domain_lock()
    sale = Sale.objects.select_for_update().filter(pk=sale_id, company_id=owner).first()
    if sale is None:
        raise ValidationError('Venda indisponível neste CNPJ.')
    previous = SaleSupplyAllocation.objects.filter(key=key).first()
    if previous:
        if (previous.actor_id, previous.consumption.item.sale_id, previous.movement_id, previous.supplier_id,
                previous.quantity, previous.reference, previous.reversal_of_id) != (
                actor.pk, sale.pk, movement_id, supplier_id, quantity, reference, None):
            raise ValidationError('Este envio já foi utilizado com outros dados.')
        return previous
    if sale.status != 'CONFIRMED':
        raise ValidationError('A venda precisa estar confirmada.')
    row = next((row for row in sale_shortfalls(sale, actor=actor) if row['movement_id'] == movement_id), None)
    if not row or not row['item_id']:
        raise ValidationError('A saída precisa ter quantidade descoberta e linha de origem identificada.')
    history = SaleSupplyAllocation.objects.filter(movement_id=movement_id)
    allocated = history.aggregate(total=Sum('quantity'))['total'] or Decimal(0)
    if quantity > row['shortfall'] - allocated:
        raise ValidationError('Quantidade maior que o saldo de origem a identificar.')
    active = history.filter(supplier_id=supplier_id, reversal_of__isnull=True, reversal__isnull=True)
    if active.annotate(normalized=Lower(Trim('reference'))).filter(normalized=reference.lower()).exists():
        raise ValidationError('Esta referência já identifica a origem desta saída para a fornecedora.')
    moves = list(sale.stock_operation.movements.filter(company_id=owner))
    source = movement_origins(sale, sale.stock_operation_id, moves)[movement_id]
    if source.movement_id != movement_id:
        SaleMovementOrigin.objects.get_or_create(movement_id=movement_id, operation_id=sale.stock_operation_id, consumption=source)
    allocation = SaleSupplyAllocation.objects.create(key=key, actor=actor, consumption=source, movement_id=movement_id,
                                                     supplier_id=supplier_id, quantity=quantity, reference=reference)
    audit(actor, allocation, 'identify_sale_supply', {}, {'sale_id': sale.pk, 'buyer_id': owner,
          'supplier_id': supplier_id, 'movement_id': movement_id, 'quantity': str(quantity), 'reference': reference})
    return allocation


@transaction.atomic
def reverse_supply(*, actor, sale_id, allocation_id, reason, key):
    owner = allocation_owner(actor)
    key, reason = _identity(key, reason)
    domain_lock()
    original = (SaleSupplyAllocation.objects.select_for_update().filter(pk=allocation_id, reversal_of__isnull=True,
                consumption__item__sale_id=sale_id, consumption__company_id=owner,
                supplier__in=suppliers_for(actor, owner)).first())
    if original is None:
        raise ValidationError('Origem indisponível neste contexto.')
    repeated = SaleSupplyAllocation.objects.filter(key=key).first()
    if repeated and (repeated.reversal_of_id, repeated.actor_id, repeated.reference) == (original.pk, actor.pk, reason):
        return repeated
    if repeated or SaleSupplyAllocation.objects.filter(reversal_of=original).exists():
        raise ValidationError('Este registro já foi utilizado ou estornado.')
    sale = original.consumption.item.sale
    if sale.status != 'CONFIRMED' or sale.stock_operation_id != original.movement.operation_id:
        raise ValidationError('Esta origem pertence a uma saída já estornada.')
    from .supply_postings import require_unposted
    require_unposted(match__origin=original)
    reversal = SaleSupplyAllocation.objects.create(key=key, movement_id=original.movement_id,
               consumption_id=original.consumption_id, supplier_id=original.supplier_id, quantity=-original.quantity,
               actor=actor, reversal_of=original, reference=reason)
    audit(actor, reversal, 'reverse_sale_supply', {'original': original.pk},
          {'sale_id': sale_id, 'buyer_id': owner, 'quantity': str(reversal.quantity), 'reason': reason})
    return reversal
