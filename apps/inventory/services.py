"""Atomic stock operations. All mutations share the same lock order."""
import hashlib
import json
import uuid
from decimal import Decimal, ROUND_HALF_UP
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import connection, transaction
from django.utils import timezone
from apps.core.models import Company
from apps.core.services import require, audit
from apps.products.models import Product
from .models import StockBalance, StockLocation, StockMovement, StockOperation

QTY = Decimal('0.0001')
MONEY = Decimal('0.000001')
ZERO = Decimal('0')
KINDS = {'OPENING','RECEIPT','ISSUE','ADJUST_IN','ADJUST_OUT','TRANSFER','SPLIT','KIT_ISSUE','REVALUE'}
COST_KINDS = {'OPENING','RECEIPT','ADJUST_IN','REVALUE'}

def _require_owner(company_id, actor=None):
    """Legacy-only commands must not inherit access to the Agro ledger."""
    if company_id != 1:
        raise PermissionDenied('Operações de estoque desta empresa ainda não estão disponíveis.')
    scope = getattr(actor, '_mvet_company_scope', None)
    if scope is not None and scope.require_operation() != company_id:
        raise PermissionDenied('Empresa da operação difere do contexto selecionado.')
    return company_id


def stock_scope(actor):
    scope = getattr(actor, '_mvet_company_scope', None)
    if scope is None:
        return 1
    if scope.group or scope.company_ids not in ((1,), (2,)):
        raise PermissionDenied
    return scope.company_ids[0]


def manual_owner(actor, company_id):
    if company_id == 1:
        return _require_owner(1, actor)
    if company_id != 2 or stock_scope(actor) != 2 or not Company.objects.filter(pk=2, active=True).exists():
        raise PermissionDenied
    require(actor, 'core.view_stock')
    require(actor, 'core.operate_stock')
    return company_id


def inventory_owner(actor, company_id, *, adjustment=False):
    """Administrators reconcile files. Count adjustments may use explicit company grants."""
    if company_id == 1:
        return _require_owner(company_id, actor)
    scope = getattr(actor, '_mvet_company_scope', None)
    if (company_id != 2 or not scope or scope.group or scope.company_ids != (2,)
            or not actor.is_active
            or not Company.objects.filter(pk=2, active=True).exists()):
        raise PermissionDenied
    if not actor.is_superuser and not (adjustment and all(actor.has_perm(code) for code in
            ('core.view_stock', 'core.operate_stock', 'core.adjust_stock'))):
        raise PermissionDenied
    return company_id


def validate_operation_owner(operation, company_id):
    """Reject an inconsistent source ledger before consuming its reversal legs."""
    _require_owner(company_id)
    if operation.company_id != company_id or operation.movements.exclude(company_id=company_id).exists():
        raise ValidationError('Empresa do livro de estoque difere do documento de origem.')


def domain_lock():
    # Also taken by catalog/composition changes and opening imports. Short critical
    # sections serialize stock writes, including idempotency checks and kit expansion.
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [763820102])

def number(value, quantum, *, zero=False):
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValidationError('Informe um número decimal válido.')
    if value >= Decimal('1000000000000'):
        raise ValidationError('Valor acima do limite permitido.')
    if value < 0 or (not zero and value == 0) or value != value.quantize(quantum):
        raise ValidationError('Valor inválido ou com casas decimais excedentes.')
    return value.quantize(quantum)

def quant(value): return value.quantize(MONEY, rounding=ROUND_HALF_UP)

def _fingerprint(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()

def _repeat(key, fingerprint, *, company_id=1, actor=None):
    manual_owner(actor, company_id)
    previous = StockOperation.objects.filter(key=key).first()
    if previous and (previous.company_id != company_id or previous.fingerprint != fingerprint):
        raise ValidationError('Este envio já foi utilizado com outros dados. Reabra o formulário.')
    return previous

def _date(date, products, *, opening=False, company_id=1):
    _require_owner(company_id)
    _check_stock_date(date, products, opening=opening, company_id=company_id)


def _check_stock_date(date, products, *, opening=False, company_id):
    company = Company.objects.get(pk=company_id)
    if date < company.cutover_date or date > timezone.localdate():
        raise ValidationError('Data fora do período entre o corte e hoje.')
    if opening and date != company.cutover_date:
        raise ValidationError('A abertura deve usar a data de corte.')
    for p in products:
        last = p.movements.filter(company_id=company_id).order_by('-operation__date', '-pk').first()
        if opening and last:
            raise ValidationError(f'{p.sku}: abertura já realizada ou produto já movimentado.')
        if last and date < last.operation.date:
            raise ValidationError(f'{p.sku}: há movimento posterior. Registre um ajuste na data atual para preservar o histórico.')

def _value_out(p, quantity, location, *, allow_negative=False, company_id=1):
    # Internal valuation only. Public commands authorize the owner before calling.
    balance = StockBalance.objects.filter(company_id=company_id, product=p, location=location).first()
    if balance is None or quantity > balance.quantity:
        if not allow_negative:
            raise ValidationError(f'{p.sku}: estoque insuficiente no depósito escolhido.')
        if balance is None or not StockMovement.objects.filter(company_id=company_id,product=p,location=location).exists():
            raise ValidationError(f'{p.sku}: sem custo de referência neste depósito. Informe-o em Movimentar estoque → Correção de custo antes de confirmar a venda.')
        return (balance.value + quant((quantity-balance.quantity)*balance.average_cost)
                if balance.quantity>0 else quant(quantity*balance.average_cost))
    return balance.value if quantity == balance.quantity else min(balance.value, quant(quantity * balance.average_cost))

def _apply(operation, product, location, quantity, value, *, average_override=None, unit_cost=None, local_average_override=None, variance_override=None):
    # Internal primitive: the calling command owns authorization and the stock lock.
    company_id = operation.company_id
    scope = getattr(operation.actor, '_mvet_company_scope', None)
    source_kind = operation.reversal_of.kind if operation.kind == 'REVERSAL' and operation.reversal_of_id else operation.kind
    agro_transfer = (scope is not None and scope.company_ids == (2,) and not scope.group
                     and operation.actor.is_superuser and
                     (company_id, source_kind) in {(1, 'SUPPLY_ISSUE'), (2, 'SUPPLY_RECEIPT')})
    agro_purchase = (scope is not None and scope.company_ids == (2,) and not scope.group
                     and company_id == 2 and operation.actor.has_perm('core.operate_purchases')
                     and ((operation.kind == 'PUR_RECEIPT' and operation.actor.has_perm('core.receive_purchases'))
                          or (operation.kind == 'PUR_RETURN' and operation.actor.has_perm('core.cancel_purchases')
                              and operation.reversal_of_id and operation.reversal_of.company_id == 2
                              and operation.reversal_of.kind == 'PUR_RECEIPT')))
    agro_sale = (scope is not None and scope.company_ids == (2,) and not scope.group
                 and company_id == 2 and operation.actor.has_perm('core.operate_sales')
                 and ((operation.kind == 'SALE_OUT' and operation.actor.has_perm('core.confirm_sales'))
                      or (operation.kind == 'REVERSAL' and source_kind == 'PARTIAL_RETURN'
                          and operation.reversal_of.company_id == 2 and operation.actor.has_perm('core.cancel_sales'))
                      or (operation.kind == 'PARTIAL_RETURN' and operation.actor.has_perm('core.cancel_sales') and quantity > 0)
                      or (operation.kind == 'SALE_RETURN' and operation.actor.has_perm('core.cancel_sales')
                          and operation.reversal_of_id and operation.reversal_of.company_id == 2
                          and operation.reversal_of.kind == 'SALE_OUT')))
    agro_inventory = company_id == 2 and (
        operation.kind in KINDS or operation.kind == 'RECONCILE' or
        (operation.kind == 'REVERSAL' and source_kind in KINDS and operation.reversal_of.company_id == 2))
    if agro_inventory:
        if operation.kind == 'RECONCILE':
            inventory_owner(operation.actor, 2)
        elif operation.kind in {'ADJUST_IN', 'ADJUST_OUT'}:
            manual_owner(operation.actor, 2)
        elif scope is not None and stock_scope(operation.actor) != 2:
            raise PermissionDenied
    if scope is not None and not agro_inventory and not agro_transfer and not agro_purchase and not agro_sale and scope.require_operation() != company_id and not (
            operation.kind == 'SUPPLY_ISSUE' and operation.actor.is_superuser or
            operation.kind == 'REVERSAL' and operation.actor.is_superuser and operation.reversal_of_id
            and operation.reversal_of.kind == 'SUPPLY_ISSUE'):
        raise PermissionDenied('Empresa da operação difere do contexto selecionado.')
    balance, _ = StockBalance.objects.get_or_create(company_id=company_id, product=product, location=location)
    balance = StockBalance.objects.select_for_update().get(pk=balance.pk)
    before_local_average = balance.average_cost
    source_value = value
    variance = ZERO
    if variance_override is not None:
        # Exact reversal, permitted only after the caller has checked chronology.
        if operation.kind not in {'REVERSAL','PUR_RETURN'}:
            raise ValidationError('Ajuste de estorno inválido.')
        variance = variance_override
        value -= variance
    elif operation.kind == 'SALE_OUT' and quantity < 0:
        value = -_value_out(product,-quantity,location,allow_negative=True,company_id=company_id)
        variance = source_value-value
    elif quantity > 0 and balance.quantity < 0 and operation.kind != 'RECONCILE':
        remaining = balance.quantity+quantity
        target = quant(remaining*(balance.average_cost if remaining<0 else source_value/quantity))
        value = target-balance.value
        variance = source_value-value
    local_q, local_v = balance.quantity + quantity, balance.value + value
    if quantity<0 and local_q<0 and operation.kind not in {'SALE_OUT','RECONCILE'} and variance_override is None:
        raise ValidationError(f'{product.sku}: estoque insuficiente no depósito escolhido.')
    if (local_q>0 and local_v<0) or (local_q<0 and local_v>0) or (local_q == 0 and local_v != 0):
        raise ValidationError(f'{product.sku}: quantidade ou valor inconsistente no depósito.')
    from django.db.models import Sum
    owner = product.balances.filter(company_id=company_id).aggregate(q=Sum('quantity'),v=Sum('value'))
    owner_q, owner_v = owner['q'] or ZERO, owner['v'] or ZERO
    before_q, before_v, before_avg = product.quantity, product.value, product.average_cost
    next_q, next_v = before_q + quantity, before_v + value
    product.quantity, product.value = next_q, next_v
    before_local = balance.quantity
    balance.quantity, balance.value = local_q, local_v
    reference = local_average_override if local_average_override is not None else (unit_cost if quantity == 0 and unit_cost is not None else before_local_average)
    if local_average_override is None and quantity>0 and before_local<0 and local_q==0:
        reference=quant(source_value/quantity)
    balance.average_cost = quant(local_v / local_q) if local_q else reference
    balance.full_clean()
    balance.save(update_fields=['quantity', 'value', 'average_cost'])
    # A net zero across two depots may legitimately retain signed value. The
    # informational aggregate cost uses positive stock, or debt if none exists.
    from django.db.models import Sum
    totals=product.balances.filter(quantity__gt=0).aggregate(q=Sum('quantity'),v=Sum('value'))
    if not totals['q']:totals=product.balances.filter(quantity__lt=0).aggregate(q=Sum('quantity'),v=Sum('value'))
    product.average_cost=quant(totals['v']/totals['q']) if totals['q'] else (average_override if average_override is not None else before_avg)
    product.full_clean()
    product.save(update_fields=['quantity','value','average_cost'])
    movement = StockMovement.objects.create(company_id=company_id, operation=operation, product=product, location=location,
        local_before_quantity=before_local,
        owner_before_quantity=owner_q, owner_after_quantity=owner_q+quantity,
        owner_before_value=owner_v, owner_after_value=owner_v+value,
        cost_variance=variance, before_local_average=before_local_average, quantity=quantity, value=value, unit_cost=unit_cost if unit_cost is not None else (quant(abs(source_value/quantity)) if quantity else product.average_cost),
        before_quantity=before_q, after_quantity=next_q, before_value=before_v, after_value=next_v,
        before_average=before_avg, after_average=product.average_cost)
    audit(operation.actor, movement, operation.kind,
          {'quantity':str(before_q),'value':str(before_v),'local_quantity':str(before_local),'local_value':str(local_v-value),'local_average':str(before_local_average)},
          {'quantity':str(next_q),'value':str(next_v),'local_quantity':str(balance.quantity),'local_value':str(balance.value),'local_average':str(balance.average_cost),'cost_variance':str(variance),'reason':operation.reason})
    return movement

@transaction.atomic
def execute(*, actor, key, kind, date, reason, product_id, location_id, quantity=ZERO,
            cost=None, target_location_id=None, target_product_id=None, target_quantity=None, company_id=1):
    manual_owner(actor, company_id)
    require(actor,'core.operate_stock')
    if kind not in KINDS: raise ValidationError('Operação inválida.')
    capability={'TRANSFER':'transfer_stock','SPLIT':'fraction_stock','REVALUE':'adjust_stock_cost','OPENING':'receive_stock','RECEIPT':'receive_stock'}.get(kind,'adjust_stock')
    require(actor,'core.'+capability)
    if kind in COST_KINDS: require(actor,'core.view_costs')
    if not reason or not reason.strip() or len(reason)>500: raise ValidationError('Informe o motivo (até 500 caracteres).')
    try: key = uuid.UUID(str(key))
    except (ValueError, TypeError): raise ValidationError('Identificador de envio inválido.')
    number(quantity, QTY, zero=kind in {'OPENING','REVALUE'})
    if kind in COST_KINDS:
        number(cost, MONEY, zero=True)
    if kind == 'REVALUE' and quantity != 0: raise ValidationError('Correção de custo não altera quantidade.')
    if kind == 'SPLIT': number(target_quantity,QTY)
    fingerprint = _fingerprint([actor.pk,kind,date,reason,product_id,location_id,quantity,cost,target_location_id,target_product_id,target_quantity])
    domain_lock()
    previous = _repeat(key, fingerprint, company_id=company_id, actor=actor)
    if previous: return previous
    p = Product.objects.get(pk=product_id)
    components = list(p.components.select_related('component').order_by('component_id')) if kind=='KIT_ISSUE' else []
    ids = {p.pk}
    if target_product_id: ids.add(int(target_product_id))
    ids.update(c.component_id for c in components)
    products = {p.pk:p for p in Product.objects.select_for_update().filter(pk__in=ids).order_by('pk')}
    p = products[p.pk]
    if len(products)!=len(ids) or any(not item.active for item in products.values()):
        raise ValidationError('Produto inexistente ou inativo.')
    location_ids = {int(location_id)}
    if target_location_id: location_ids.add(int(target_location_id))
    locations = {loc.pk:loc for loc in StockLocation.objects.select_for_update().filter(pk__in=location_ids).order_by('pk')}
    if len(locations)!=len(location_ids) or any(not loc.active for loc in locations.values()):
        raise ValidationError('Local inexistente ou inativo.')
    loc = locations[int(location_id)]
    if (kind=='KIT_ISSUE') != (p.kind=='KIT'):
        raise ValidationError('Use saída de kit para kits virtuais; demais operações exigem produto simples.')
    _check_stock_date(date,products.values(),opening=kind=='OPENING',company_id=company_id)
    operation = StockOperation.objects.create(company_id=company_id, key=key,fingerprint=fingerprint,kind=kind,date=date,reason=reason.strip(),actor=actor)
    if kind in {'OPENING','RECEIPT','ADJUST_IN'}:
        _apply(operation,p,loc,quantity,quant(quantity*cost),average_override=cost if quantity==0 else None,unit_cost=cost)
    elif kind in {'ISSUE','ADJUST_OUT'}:
        _apply(operation,p,loc,-quantity,-_value_out(p,quantity,loc,company_id=company_id))
    elif kind=='REVALUE':
        balance = StockBalance.objects.filter(company_id=company_id, product=p, location=loc).first()
        if balance is None or balance.quantity == 0:
            _apply(operation,p,loc,ZERO,ZERO,average_override=cost,unit_cost=cost)
        else:
            _apply(operation,p,loc,ZERO,quant(balance.quantity*cost)-balance.value,unit_cost=cost)
    elif kind=='TRANSFER':
        if not target_location_id or int(target_location_id)==loc.pk: raise ValidationError('Escolha outro local de destino.')
        value = _value_out(p,quantity,loc,company_id=company_id)
        _apply(operation,p,loc,-quantity,-value)
        _apply(operation,p,locations[int(target_location_id)],quantity,value)
    elif kind=='SPLIT':
        if not target_product_id or int(target_product_id)==p.pk: raise ValidationError('Escolha outro produto de destino.')
        target = products[int(target_product_id)]
        if target.kind!='SIMPLE': raise ValidationError('O destino deve ser produto simples.')
        value = _value_out(p,quantity,loc,company_id=company_id)
        _apply(operation,p,loc,-quantity,-value)
        _apply(operation,target,locations[int(target_location_id)] if target_location_id else loc,target_quantity,value)
    elif kind=='KIT_ISSUE':
        if not components: raise ValidationError('Cadastre os componentes do kit antes de movimentar.')
        audit(actor, p, 'kit_issue', after={'company': company_id, 'operation': operation.pk,
             'sku': p.sku, 'quantity': str(quantity), 'location': loc.pk})
        for item in components:
            component = products[item.component_id]
            if component.kind!='SIMPLE': raise ValidationError('Kits aninhados não são permitidos.')
            consumed = number(item.quantity*quantity,QTY)
            _apply(operation,component,loc,-consumed,-_value_out(component,consumed,loc,company_id=company_id))
    return operation

@transaction.atomic
def reverse(*,actor,operation_id,key,date,reason,company_id=1):
    manual_owner(actor, company_id)
    require(actor,'core.reverse_stock')
    require(actor,'core.operate_stock')
    require(actor,'core.view_costs')
    if not reason.strip() or len(reason)>500: raise ValidationError('Informe o motivo do estorno.')
    domain_lock()
    fingerprint=_fingerprint([actor.pk,'REVERSAL',operation_id,date,reason])
    previous=_repeat(key,fingerprint,company_id=company_id,actor=actor)
    if previous:return previous
    original=StockOperation.objects.get(pk=operation_id, company_id=company_id)
    if original.kind == 'RECONCILE':
        raise ValidationError('Conciliação preservada para auditoria. Corrija por contagem, ajuste de custo ou nova data-base.')
    if original.kind in {'SALE_OUT','SALE_RETURN','PARTIAL_RETURN','PUR_RECEIPT','PUR_RETURN','SUPPLY_ISSUE','SUPPLY_RECEIPT'}:
        raise ValidationError('Operação vinculada a compra ou venda. Utilize o cancelamento na tela correspondente.')
    if original.kind=='REVERSAL' or StockOperation.objects.filter(reversal_of=original).exists():
        raise ValidationError('Operação já estornada ou é um estorno.')
    if original.kind not in KINDS or original.movements.exclude(company_id=company_id).exists():
        raise ValidationError('Movimento incompatível com o livro da empresa.')
    moves=list(original.movements.order_by('-pk'))
    products={p.pk:p for p in Product.objects.select_for_update().filter(pk__in=[m.product_id for m in moves]).order_by('pk')}
    for p in products.values():
        if p.movements.filter(company_id=company_id, operation__reversal__isnull=True).exclude(operation__kind='REVERSAL').order_by('-pk').first().operation_id!=original.pk:
            raise ValidationError('Há movimentos posteriores. Estorne-os primeiro ou registre um ajuste atual.')
    _check_stock_date(date,products.values(),company_id=company_id)
    operation=StockOperation.objects.create(company_id=company_id, key=key,fingerprint=fingerprint,kind='REVERSAL',date=date,reason=reason,actor=actor,reversal_of=original)
    for m in moves:
        _apply(operation,products[m.product_id],m.location,-m.quantity,-(m.value+m.cost_variance),variance_override=-m.cost_variance,average_override=m.before_average,unit_cost=m.unit_cost,local_average_override=prior_local_average(m))
    return operation


def prior_local_average(movement):
    if movement.company_id not in (1, 2):
        raise PermissionDenied
    if movement.before_local_average is not None:
        return movement.before_local_average
    # Pre-1.5 immutable movements have no local snapshot. Recover from their ledger.
    from django.db.models import Sum
    previous = StockMovement.objects.filter(company_id=movement.company_id, product_id=movement.product_id, location_id=movement.location_id, pk__lt=movement.pk)
    totals = previous.aggregate(q=Sum('quantity'), v=Sum('value'))
    if totals['q']:
        return quant(totals['v'] / totals['q'])
    last = previous.order_by('-pk').first()
    return last.unit_cost if last else ZERO


@transaction.atomic
def transfer_batch(*, actor, key, date, reason, location_id, target_location_id, items, company_id=1):
    """One immutable operation for the entire shipment, with atomic replay protection."""
    manual_owner(actor, company_id)
    require(actor, 'core.operate_stock')
    require(actor, 'core.transfer_stock')
    if not reason or not reason.strip() or len(reason) > 500:
        raise ValidationError('Informe o motivo (até 500 caracteres).')
    try:
        key = uuid.UUID(str(key))
        location_id, target_location_id = int(location_id), int(target_location_id)
    except (ValueError, TypeError):
        raise ValidationError('Identificador ou depósito inválido.')
    if location_id == target_location_id:
        raise ValidationError('Escolha outro local de destino.')
    if not 1 <= len(items) <= 200:
        raise ValidationError('Informe entre 1 e 200 produtos.')
    normalized = []
    for product_id, quantity in items:
        try: product_id = int(product_id)
        except (ValueError, TypeError): raise ValidationError('Produto inválido.')
        normalized.append((product_id, number(quantity, QTY)))
    normalized.sort()
    ids = [pk for pk, quantity in normalized]
    if len(set(ids)) != len(ids):
        raise ValidationError('Produto repetido. Informe a quantidade total em uma única linha por SKU.')
    fingerprint = _fingerprint([actor.pk, 'TRANSFER_BATCH', date, reason, location_id, target_location_id, normalized])
    domain_lock()
    previous = _repeat(key, fingerprint,company_id=company_id,actor=actor)
    if previous: return previous
    products = {p.pk:p for p in Product.objects.select_for_update().filter(pk__in=ids).order_by('pk')}
    if len(products) != len(ids) or any(not p.active or p.kind != 'SIMPLE' for p in products.values()):
        raise ValidationError('Selecione somente produtos simples e ativos.')
    locations = {loc.pk:loc for loc in StockLocation.objects.select_for_update().filter(pk__in=[location_id,target_location_id]).order_by('pk')}
    if len(locations) != 2 or any(not loc.active for loc in locations.values()):
        raise ValidationError('Selecione depósitos ativos.')
    _check_stock_date(date, products.values(),company_id=company_id)
    values = {pk:_value_out(products[pk], quantity, locations[location_id],company_id=company_id) for pk,quantity in normalized}
    operation = StockOperation.objects.create(company_id=company_id, key=key, fingerprint=fingerprint, kind='TRANSFER', date=date, reason=reason.strip(), actor=actor)
    for pk, quantity in normalized:
        _apply(operation, products[pk], locations[location_id], -quantity, -values[pk])
        _apply(operation, products[pk], locations[target_location_id], quantity, values[pk])
    return operation
