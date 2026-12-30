"""External manual purchases. Imported invoices keep their own validation path."""
from decimal import Decimal, ROUND_HALF_UP, localcontext

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from apps.core.models import Company
from apps.expenses.services import category_path, require_owner
from apps.finance.models import FinancialAccount
from apps.inventory.services import domain_lock
from . import services
from .models import Purchase, Supplier


def manual_orders():
    return Purchase.objects.filter(company_id=2, source='manual', external_id='', bling_import__isnull=True)


def validate_supplier(supplier):
    current = Supplier.objects.select_for_update().get(pk=supplier.pk)
    if current.document and Company.objects.filter(cnpj=current.document).exists():
        raise ValidationError('Fornecedor do Grupo. Use o fluxo interempresas.')
    return current


@transaction.atomic
def save(*, actor, data, items, purchase_id, key, **kwargs):
    require_owner(actor, 2, 'core.operate_purchases')
    domain_lock()
    if purchase_id:
        get_object_or_404(manual_orders().select_for_update(of=('self',)), pk=purchase_id)
    data['supplier'] = validate_supplier(data['supplier'])
    if data.get('acquisition_kind') == 'BONUS' and data.get('account'):
        raise ValidationError('Bonificação não tem conta de pagamento.')
    for line in items:
        if not line['moves_stock']:
            require_owner(actor, 2, 'core.operate_expenses')
            line['expense_date'] = line.get('expense_date') or data['date']
            if not line['category_id']:
                raise ValidationError('Escolha uma categoria da Agro para o item sem estoque.')
        price = line['unit_cost']
        if price.as_tuple().exponent < -6:
            with localcontext() as ctx:
                ctx.prec = 48
                gross = (price * line['quantity']).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                line['unit_cost'] = price.quantize(Decimal('.000001'), rounding=ROUND_HALF_UP)
                line['fiscal_components'] = dict(fiscal_price=str(price), fiscal_gross=str(gross))
    order = services._save_draft(actor=actor, company_id=2, purchase_id=purchase_id,
                                 key=key, data=data, items=items, **kwargs)
    if order.source != 'manual' or hasattr(order, 'bling_import'):
        raise ValidationError('Identificador de envio incompatível.')
    return order


ACTIONS = {'confirm': ('confirm_purchases',), 'receive': ('receive_purchases',),
           'direct': ('confirm_purchases', 'receive_purchases'), 'cancel': ('cancel_purchases',)}


@transaction.atomic
def transition(actor, pk, action, revision, date=None, reason=''):
    if action not in ACTIONS:
        raise ValidationError('Ação inválida.')
    require_owner(actor, 2, 'core.operate_purchases', *['core.' + code for code in ACTIONS[action]])
    domain_lock()
    order = get_object_or_404(manual_orders().select_for_update(of=('self',)), pk=pk)
    if order.revision != revision:
        raise ValidationError('A compra mudou. Confira a versão atual.')
    if action == 'cancel':
        if order.status not in ('ORDERED', 'RECEIVED'):
            raise ValidationError('Selecione uma compra confirmada ou recebida.')
        return services._cancel_agro_locked(order, actor, reason)
    supplier = validate_supplier(order.supplier)
    if supplier.document != order.supplier_document_snapshot:
        raise ValidationError('O documento do fornecedor mudou. Confira o cadastro.')
    if action in ('direct', 'confirm'):
        if order.status != 'DRAFT' or (order.acquisition_kind == 'NORMAL' and order.total <= 0):
            raise ValidationError('Confira o rascunho e o valor da compra.')
        if order.account_id and not FinancialAccount.objects.select_for_update().filter(
                pk=order.account_id, company_id=2, active=True).exists():
            raise ValidationError('Conta prevista indisponível.')
        for line in order.items.filter(moves_stock=False).select_related('category'):
            require_owner(actor, 2, 'core.operate_expenses')
            if not line.category_id or category_path(line.category, expense=False, company_id=2) != line.category_snapshot:
                raise ValidationError('Confira a categoria de despesa da Agro.')
        services._confirm_locked(order, actor, revision)
    if action in ('direct', 'receive'):
        if not date or not order.items.filter(moves_stock=True).exists():
            raise ValidationError('Recebimento exige data e mercadorias.')
        services._receive_locked(order, actor, date, order.revision)
    return order
