"""Sales authorization and atomic transitions; stock shares the inventory mutex."""
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from apps.core.models import Company
from apps.core.services import require, audit
from apps.products.models import Product
from apps.inventory.models import StockLocation, StockOperation
from apps.inventory.services import _check_stock_date, domain_lock, number, QTY, _fingerprint, _apply, _value_out, quant, _require_owner, validate_operation_owner
from .models import Sale, SaleItem, SaleConsumption, SalesChannel, TaxRule, SaleExtraCost
from .stock_origins import movement_origins, record_origins

FINANCIAL_FIELDS = ['products_amount','discount','shipping_received','shipping_paid','fees','difal','commission','other_costs']
EDIT_FIELDS = ['customer_name','commission_payee','commission_manual_total','date','invoice_number','invoice_series','channel','location',*FINANCIAL_FIELDS,'tax_rule','tax_override','tax_reason','notes','revenue_adjustment','revenue_adjustment_reason']
CENT = Decimal('0.01')

def snapshot(sale):
    result = {field:str(getattr(sale,field)) for field in EDIT_FIELDS}
    result.update(status=sale.status, revision=sale.revision, items=[{'product':i.product_id,'quantity':str(i.quantity)} for i in sale.items.all()])
    result['commission_installments']=sale.commission_installments
    result['extra_costs']=[{'name':e.name,'amount':str(e.amount)} for e in sale.extra_costs.all()]
    return result

def validate(sale, *, partial=False):
    company = Company.objects.get(pk=sale.company_id)
    if not company.cutover_date <= sale.date <= timezone.localdate():
        raise ValidationError('Data comercial deve estar entre o corte e hoje.')
    if (sale.channel_id or not partial) and not SalesChannel.objects.filter(pk=sale.channel_id,company_id=sale.company_id,active=True).exists(): raise ValidationError('Selecione um canal ativo antes de confirmar.')
    if (sale.location_id or not partial) and not StockLocation.objects.filter(pk=sale.location_id,active=True).exists(): raise ValidationError('Selecione um estoque ativo antes de confirmar.')
    for field in FINANCIAL_FIELDS: number(getattr(sale,field),CENT,zero=True)
    if sale.discount > sale.products_amount: raise ValidationError('Desconto não pode exceder o valor dos produtos.')
    number(abs(sale.revenue_adjustment), CENT, zero=True)
    if sale.revenue < 0: raise ValidationError('Receita operacional não pode ser negativa.')
    if sale.tax_override is not None:
        number(sale.tax_override,CENT,zero=True)
        if not sale.tax_reason.strip(): raise ValidationError('Informe o motivo do imposto manual, inclusive para isenção ou valor zero.')
    elif not sale.tax_rule_id: raise ValidationError('Selecione uma regra tributária ou informe imposto manual e motivo.')
    if sale.tax_rule_id:
        rule=TaxRule.objects.get(pk=sale.tax_rule_id)
        if rule.company_id != sale.company_id:
            raise ValidationError('A regra tributária pertence a outra empresa.')
        if not rule.active or sale.date < rule.starts_on or (rule.ends_on and sale.date > rule.ends_on):
            raise ValidationError('Regra tributária inativa ou fora da vigência na data comercial.')
    if sale.commission_payee_id and (not sale.commission_payee.active or sale.commission_payee.company_id != sale.company_id):
        raise ValidationError('Selecione um comissionado ativo da empresa da venda.')
    from .installments import normalize_terms
    sale.commission_installments=normalize_terms(sale.commission_installments,sale.date,sale.products_amount-sale.discount+sale.shipping_received)
    return company

@transaction.atomic
def save_draft(*,actor,key,data,items,sale_id=None,revision=0,extra_costs=None,commission_installments=None,company_id=1,agro_partner=None,agro_fixed=None):
    if company_id == 2:
        from .tax_access import require_agro_configuration
        require_agro_configuration(actor, 'core.operate_sales', 'core.view_sales')
        if (data.get('commission_payee') or data.get('commission_manual_total') is not None
                or data.get('commission')):
            raise ValidationError('Use as condições de comissão próprias da Agro.')
    else:
        if agro_partner or agro_fixed is not None:
            raise ValidationError('Condições da Agro em venda de outra empresa.')
        require(actor,'core.operate_sales')
        _require_owner(company_id, actor)
    domain_lock()
    data = dict(data)
    data.setdefault('customer_name', '')
    data.setdefault('commission_payee', None)
    data.setdefault('commission_manual_total', None)
    data.setdefault('revenue_adjustment', Decimal('0'))
    data.setdefault('revenue_adjustment_reason', '')
    if actor.is_superuser:
        for field in FINANCIAL_FIELDS: data.setdefault(field, Decimal('0'))
        for field in ['invoice_number', 'invoice_series', 'tax_reason', 'notes']: data.setdefault(field, '')
        for field in ['channel', 'location', 'tax_rule', 'tax_override']: data.setdefault(field, None)
        data['date'] = data.get('date') or timezone.localdate()
        if data['tax_override'] is None and not data['tax_rule']: data['tax_override'] = Decimal('0')
        if data['tax_override'] is not None and not data['tax_reason'].strip(): data['tax_reason'] = 'Imposto manual definido pelo master.'
    extra_costs=extra_costs or []
    if len(extra_costs)>100:raise ValidationError("Limite de 100 taxas extras por venda.")
    for name,amount in extra_costs:
        if not name.strip() or len(name)>120:raise ValidationError("Informe a descrição da taxa extra.")
        number(amount,CENT,zero=True)
    key=UUID(str(key))
    fingerprint=_fingerprint([actor.pk,{k:str(v.pk if hasattr(v,'pk') else v) for k,v in data.items()},items,extra_costs,commission_installments])
    if agro_partner or agro_fixed is not None:
        fingerprint = _fingerprint([fingerprint, getattr(agro_partner, 'pk', None), str(agro_fixed)])
    if sale_id is None:
        previous=Sale.objects.filter(company_id=company_id,key=key).first()
        if previous:
            if (company_id == 2 and previous.source != 'manual') or previous.creation_fingerprint!=fingerprint: raise ValidationError('Envio já utilizado com outros dados.')
            return previous
        sale=Sale(company_id=company_id,key=key,creation_fingerprint=fingerprint,created_by=actor)
        before={}
    else:
        sale=Sale.objects.select_for_update().get(pk=sale_id,company_id=company_id)
        if company_id == 2 and sale.source != 'manual':
            raise ValidationError('Use a conferência do Bling.')
        if sale.status!='DRAFT': raise ValidationError('Somente rascunhos podem ser editados.')
        if sale.revision!=revision: raise ValidationError('A venda mudou em outra sessão. Reabra a edição.')
        before=snapshot(sale)
    if (not items and not actor.is_superuser) or len(items)>100: raise ValidationError('Informe de 1 a 100 itens.')
    if (data['revenue_adjustment'] != sale.revenue_adjustment or data['revenue_adjustment_reason'] != sale.revenue_adjustment_reason) and not actor.is_superuser:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    if data['revenue_adjustment'] and not data['revenue_adjustment_reason'].strip():
        data['revenue_adjustment_reason'] = 'Ajuste gerencial definido pelo master.'
    products={p.pk:p for p in Product.objects.filter(pk__in=[i[0] for i in items],active=True)}
    for pid,quantity in items:
        number(quantity,QTY)
        if pid not in products: raise ValidationError('Produto inexistente ou inativo.')
    for field in EDIT_FIELDS: setattr(sale,field,data[field])
    if commission_installments is not None:
        sale.commission_installments=commission_installments
    sale.customer_name=sale.customer_name.strip()
    if sale.commission_manual_total is not None:
        sale.commission_manual_total=number(sale.commission_manual_total,CENT,zero=True)
        sale.commission=sale.commission_manual_total
    sale.invoice_number=sale.invoice_number.strip().upper()
    sale.invoice_series=sale.invoice_series.strip().upper()
    if not sale.invoice_number: sale.invoice_series = ''
    # Normalize numeric NF/series so leading zeroes do not bypass duplicate checks.
    for field in ['invoice_number','invoice_series']:
        value=getattr(sale,field)
        if value.isdecimal():setattr(sale,field,str(int(value)))
    sale.extra_costs_total=sum((amount for _,amount in extra_costs),Decimal("0"))
    validate(sale, partial=actor.is_superuser)
    sale.revision+=1
    sale.full_clean(exclude=['stock_operation','return_operation','confirmed_by','cancelled_by','confirmed_at','cancelled_at','tax_snapshot'])
    sale.save()
    if company_id == 2:
        from apps.commissions.agro_registry import save_choice
        save_choice(sale, actor, agro_partner, agro_fixed)
    sale.extra_costs.all().delete()
    for name,amount in extra_costs:SaleExtraCost.objects.create(company_id=sale.company_id,sale=sale,name=name.strip(),amount=amount)
    sale.items.all().delete()
    for pid,quantity in items: SaleItem.objects.create(company_id=sale.company_id,sale=sale,product_id=pid,quantity=quantity)
    audit(actor,sale,'save_sale_draft',before,snapshot(sale))
    return sale

@transaction.atomic
def confirm(*,actor,sale_id,revision):
    require(actor,'core.confirm_sales')
    require(actor,'core.operate_sales')
    domain_lock()
    sale=Sale.objects.select_for_update().get(pk=sale_id)
    _require_owner(sale.company_id, actor)
    if sale.status=='CONFIRMED': return sale
    if sale.status!='DRAFT': raise ValidationError('Venda cancelada não pode ser confirmada.')
    if sale.revision!=revision: raise ValidationError('A venda foi alterada. Revise os dados antes de confirmar.')
    return _post_sale(actor, sale)


def _post_sale(actor, sale):
    """Called inside the locked confirmation transaction for the authorized document."""
    if sale.company_id == 2:
        from .tax_access import require_agro_configuration
        permissions = ('core.view_sales',) if sale.source == 'manual' else ('core.approve_bling', 'core.review_bling')
        require_agro_configuration(actor, 'core.operate_sales', 'core.confirm_sales', *permissions)
    company=validate(sale)
    items=list(sale.items.select_related('product'))
    if not items: raise ValidationError('Venda sem itens.')
    expanded=[]
    for item in items:
        if not item.product.active: raise ValidationError('Produto inativo.')
        if item.product.kind=='KIT':
            parts=list(item.product.components.all())
            if not parts: raise ValidationError('Kit sem componentes.')
            expanded.append((item,[(p.component_id,number(p.quantity*item.quantity,QTY)) for p in parts]))
        else:expanded.append((item,[(item.product_id,item.quantity)]))
    ids={pid for _,parts in expanded for pid,_ in parts}
    products={p.pk:p for p in Product.objects.select_for_update().filter(pk__in=ids).order_by('pk')}
    if any(not p.active or p.kind!='SIMPLE' for p in products.values()):raise ValidationError('Componente inativo ou kit aninhado.')
    today=timezone.localdate()
    _check_stock_date(today,products.values(),company_id=sale.company_id)
    operation=StockOperation.objects.create(company_id=sale.company_id, kind='SALE_OUT',date=today,actor=actor,reason=sale.reference,fingerprint=_fingerprint(['sale',sale.pk]))
    cmv=Decimal('0')
    for item,parts in expanded:
        item.cmv=Decimal('0')
        for pid,quantity in parts:
            product=products[pid];value=_value_out(product,quantity,sale.location,allow_negative=True,company_id=sale.company_id)
            movement=_apply(operation,product,sale.location,-quantity,-value)
            SaleConsumption.objects.create(company_id=sale.company_id,item=item,movement=movement)
            item.cmv+=value
        item.unit_cost=quant(item.cmv/item.quantity)
        item.sku_snapshot=item.product.sku;item.name_snapshot=item.product.name
        item.full_clean();item.save();cmv+=item.cmv
    from .taxes import calculate_tax
    sale.tax_amount,sale.tax_snapshot=calculate_tax(sale)
    sale.cmv=cmv;sale.minimum_margin=company.minimum_margin
    sale.status='CONFIRMED';sale.stock_operation=operation;sale.confirmed_by=actor;sale.confirmed_at=timezone.now();sale.revision+=1
    from apps.commissions import agro
    rule = agro.prepare(sale, actor) if sale.company_id == 2 else None
    sale.save()
    if sale.company_id == 2:
        agro.bind(sale, rule, actor)
    if sale.company_id == 1:
        from apps.commissions.services import create_from_confirmed_sale
        create_from_confirmed_sale(actor=actor,sale=sale)
    sale.refresh_from_db()
    audit(actor,sale,'confirm_sale',{'status':'DRAFT'},{'status':sale.status,'cmv':str(cmv),'tax':sale.tax_snapshot,'tax_amount':str(sale.tax_amount),'stock_operation':operation.pk})
    return sale

@transaction.atomic
def cancel(*,actor,sale_id,reason):
    require(actor,'core.cancel_sales')
    require(actor,'core.operate_sales')
    if not reason.strip() or len(reason)>500: raise ValidationError('Informe o motivo do cancelamento (até 500 caracteres).')
    domain_lock()
    sale=Sale.objects.select_for_update().get(pk=sale_id)
    _require_owner(sale.company_id, actor)
    from .supply_postings import require_unposted
    require_unposted(match__origin__consumption__item__sale=sale)
    if sale.status=='CANCELLED':return sale
    from apps.finance.services import cancel_origin
    cancel_origin(actor,reason,sale=sale)
    return _cancel_sale(actor, sale, reason)


def _cancel_sale(actor, sale, reason):
    if sale.company_id == 2:
        if sale.items.filter(partial_returns__isnull=False, partial_returns__operation__reversal=None).exists():
            raise ValidationError('Venda com devolução parcial não admite cancelamento integral duplicado.')
        from apps.finance.services import _cancel_titles, Title
        _cancel_titles(actor, Title.objects.filter(company_id=2, sale=sale), reason)
    previous=sale.status
    if previous=='CONFIRMED':
        if sale.company_id == 1:
            validate_operation_owner(sale.stock_operation, sale.company_id)
        else:
            from .tax_access import require_agro_configuration
            require_agro_configuration(actor, 'core.operate_sales', 'core.cancel_sales')
            if (sale.stock_operation.company_id != 2 or sale.stock_operation.kind != 'SALE_OUT'
                    or sale.stock_operation.movements.exclude(company_id=2).exists()):
                raise ValidationError('Movimentação incompatível com a venda da Agro.')
        moves=list(sale.stock_operation.movements.select_related('location').order_by('pk'))
        products={p.pk:p for p in Product.objects.select_for_update().filter(pk__in=[m.product_id for m in moves]).order_by('pk')}
        today=timezone.localdate()
        _check_stock_date(today,products.values(),company_id=sale.company_id)
        operation=StockOperation.objects.create(company_id=sale.company_id, kind='SALE_RETURN',date=today,actor=actor,reason=reason.strip(),fingerprint=_fingerprint(['cancel_sale',sale.pk]),reversal_of=sale.stock_operation)
        sources = movement_origins(sale, sale.stock_operation_id, moves)
        returned = []
        for movement in moves:
            entry = _apply(operation,products[movement.product_id],movement.location,-movement.quantity,-(movement.value+movement.cost_variance),unit_cost=movement.unit_cost)
            returned.append((entry, sources.get(movement.pk)))
        record_origins(operation, returned)
        sale.return_operation=operation
    sale.status='CANCELLED';sale.cancelled_by=actor;sale.cancelled_at=timezone.now();sale.cancellation_reason=reason.strip();sale.revision+=1;sale.save()
    if sale.company_id == 1:
        from apps.commissions.services import sale_state_changed
        sale_state_changed(sale,actor,reason)
    audit(actor,sale,'cancel_sale',{'status':previous},{'status':sale.status,'reason':reason,'stock_operation':sale.return_operation_id})
    return sale

@transaction.atomic
def save_configuration(*,actor,model,data,pk=None,company_id=1):
    if model not in (SalesChannel, TaxRule):
        raise ValidationError("Cadastro comercial inválido.")
    if model is TaxRule:
        from .tax_access import require_tax_management
        require_tax_management(actor, company_id)
        fields = {'name','rate','base','starts_on','ends_on','active'}
    elif company_id == 2:
        from .tax_access import require_agro_configuration
        require_agro_configuration(actor, 'core.manage_channels')
        fields = {'name', 'active'}
    else:
        _require_owner(company_id, actor)
        require(actor,'core.manage_channels')
        fields = {'name','commission_payee','active'}
    if "company" in data or "company_id" in data:
        raise ValidationError("Empresa divergente do contexto selecionado.")
    if data.keys() - fields:
        raise ValidationError('Campo de configuração desconhecido.')
    domain_lock()
    obj=model.objects.select_for_update().get(pk=pk,company_id=company_id) if pk else model(company_id=company_id)
    if model is SalesChannel and 'commission_payee' in data and data['commission_payee']!=obj.commission_payee:
        require(actor,'core.manage_commissions')
        if data['commission_payee'] and (not data['commission_payee'].active or data['commission_payee'].company_id != company_id):raise ValidationError('Selecione um comissionado ativo da mesma empresa.')
    before={k:str(getattr(obj,k)) for k in data}
    if model is TaxRule and pk and any(k in data and data[k]!=getattr(obj,k) for k in ['rate','base','starts_on']):
        raise ValidationError('Use Alíquota e vigência para alterar a tributação com histórico.')
    for k,v in data.items():setattr(obj,k,v)
    obj.full_clean();obj.save()
    audit(actor,obj,'sales_configuration',before,dict({k:str(v) for k,v in data.items()},company_id=company_id))
    return obj


def check_agro_coverage(sale):
    from .models import AgroCoverage
    if AgroCoverage.objects.filter(consumption__item__sale=sale, transfer__incoming__reversal__isnull=True).exists():
        raise ValidationError('Estorne a regularização interempresas antes de alterar a venda.')
