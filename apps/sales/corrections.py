"""Audited corrections, including explicit relocation of historical stock exits."""
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone
from apps.inventory.models import StockOperation, StockLocation
from apps.products.models import Product
from apps.accounts.access import master
from apps.core.services import audit
from .stock_origins import movement_origins, record_origins
from apps.inventory.services import domain_lock, number, _apply, _check_stock_date, _fingerprint, _require_owner, validate_operation_owner
from apps.finance.models import FinancialTitle
from .models import Sale, SaleCorrection, SalesChannel

FIELDS=('products_amount','discount','shipping_received','shipping_paid','fees','difal','commission','other_costs')
SNAPSHOT_FIELDS=(*FIELDS,'tax_amount','tax_snapshot')

def snapshot(sale):
    values = {name:getattr(sale,name) if name=='tax_snapshot' else str(getattr(sale,name)) for name in SNAPSHOT_FIELDS}
    values.update(channel_id=sale.channel_id, location_id=sale.location_id, stock_operation_id=sale.stock_operation_id,
                  channel_name=str(sale.channel), location_name=str(sale.location))
    return values


def authorize_correction(sale, actor):
    if sale.company_id != 2:
        return _require_owner(sale.company_id, actor)
    from .tax_access import require_agro_configuration
    require_agro_configuration(actor, 'core.view_sales', 'core.operate_sales', 'core.view_costs')
    if sale.source == 'bling':
        from apps.integrations.services import _lock_sale_review
        require_agro_configuration(actor, 'core.review_bling')
        invoice = getattr(sale, 'bling_import', None)
        if not invoice or _lock_sale_review(actor, invoice.pk, 2).sale_id != sale.pk:
            raise ValidationError('Confira o vínculo da nota com a Agro.')


def check_agro_links(sale):
    from .models import GroupReview
    from .services import check_agro_coverage
    from .supply_postings import require_unposted
    check_agro_coverage(sale)
    require_unposted(match__origin__consumption__item__sale=sale)
    if GroupReview.objects.filter(sale=sale, successor=None, decision='INTERNAL').exists():
        raise ValidationError('Venda interna exige revisão do fornecimento entre empresas.')
    if sale.items.filter(partial_returns__isnull=False, partial_returns__operation__reversal=None).exists():
        raise ValidationError('Venda com devolução parcial exige conferência do custo remanescente.')


def relocate(sale, location, actor, key, reason):
    authorize_correction(sale, actor)
    original = sale.stock_operation
    if not original or original.kind != 'SALE_OUT' or StockOperation.objects.filter(reversal_of=original).exists():
        raise ValidationError('Saída de estoque ausente ou já estornada. Confira o histórico da venda.')
    if sale.company_id == 2:
        if original.company_id != 2 or original.movements.exclude(company_id=2).exists():
            raise ValidationError('Estoque de outra empresa vinculado à venda.')
    else:
        validate_operation_owner(original,sale.company_id)
    moves = list(original.movements.select_related('location').order_by('pk'))
    if not moves or any(m.location_id != sale.location_id or m.quantity >= 0 for m in moves):
        raise ValidationError('Saída de estoque incompatível com o depósito da venda.')
    if -sum((m.value + m.cost_variance for m in moves), Decimal(0)) != sale.cmv:
        raise ValidationError('Saída de estoque não corresponde ao CMV histórico.')
    products = {p.pk:p for p in Product.objects.select_for_update().filter(pk__in=[m.product_id for m in moves]).order_by('pk')}
    if any(not p.active for p in products.values()):
        raise ValidationError('Há produto inativo. Revise o cadastro antes de trocar o depósito.')
    today = timezone.localdate()
    _check_stock_date(today, products.values(),company_id=sale.company_id)
    returned = StockOperation.objects.create(company_id=sale.company_id, kind='SALE_RETURN', date=today, actor=actor, reason=reason,
        reversal_of=original, fingerprint=_fingerprint(['correct_sale_return', sale.pk, str(key)]))
    if sale.company_id == 2:
        from .stock_origins import agro_issue_sources
        sources = agro_issue_sources(sale, original, moves)
    else:
        sources = movement_origins(sale, original.pk, moves)
    returns = []
    for m in moves:
        entry = _apply(returned, products[m.product_id], m.location, -m.quantity, -(m.value+m.cost_variance), unit_cost=m.unit_cost)
        returns.append((entry, sources.get(m.pk)))
    record_origins(returned, returns)
    outgoing = StockOperation.objects.create(company_id=sale.company_id, kind='SALE_OUT', date=today, actor=actor, reason=reason,
        reversal_of=returned, fingerprint=_fingerprint(['correct_sale_location', sale.pk, str(key)]))
    issues = []
    for m in moves:
        entry = _apply(outgoing, products[m.product_id], location, m.quantity, m.value+m.cost_variance, unit_cost=m.unit_cost)
        issues.append((entry, sources.get(m.pk)))
    record_origins(outgoing, issues)
    return outgoing


@transaction.atomic
def correct_sale(*,actor,sale_id,revision,key,reason,values,channel_id=None,location_id=None,tax_mode='keep',tax_rate=None,tax_amount=None):
    master(actor);domain_lock();key=UUID(str(key));reason=reason.strip()
    if not reason or len(reason)>500:raise ValidationError('Informe o motivo da correção (até 500 caracteres).')
    if set(values)!=set(FIELDS):raise ValidationError('Campos de correção inválidos.')
    values={name:number(value,Decimal('.01'),zero=True) for name,value in values.items()}
    if tax_mode not in ('keep','rate','amount'):raise ValidationError('Modo de correção do imposto inválido.')
    tax_request={'mode':tax_mode}
    if tax_mode=='rate':
        tax_rate=number(tax_rate,Decimal('.0001'),zero=True)
        if tax_rate>100:raise ValidationError('Alíquota deve estar entre 0 e 100%.')
        tax_request['rate']=str(tax_rate)
    elif tax_mode=='amount':
        tax_amount=number(tax_amount,Decimal('.01'),zero=True)
        tax_request['amount']=str(tax_amount)
    sale=Sale.objects.select_for_update().get(pk=sale_id)
    authorize_correction(sale, actor)
    agro = sale.company_id == 2
    agro_plan = getattr(sale, 'agro_plan', None) if agro else None
    channel_id = sale.channel_id if channel_id is None else int(channel_id)
    location_id = sale.location_id if location_id is None else int(location_id)
    prior=SaleCorrection.objects.filter(key=key).first()
    if prior:
        if prior.after.get('tax_correction_request',{'mode':'keep'})!=tax_request:
            raise ValidationError('Envio já utilizado com outra correção de imposto.')
        if prior.sale_id!=sale.pk or prior.actor_id!=actor.pk or prior.before_revision!=revision or prior.reason!=reason or any(Decimal(prior.after[name])!=value and not (name=='commission' and (agro_plan or hasattr(sale,'commission_plan')) and Decimal(prior.before[name])==value) for name,value in values.items()):
            raise ValidationError('Envio já utilizado com outros dados.')
        if prior.after.get('channel_id', sale.channel_id) != channel_id or prior.after.get('location_id', sale.location_id) != location_id:
            raise ValidationError('Envio já utilizado com outro canal ou depósito.')
        if sale.revision!=revision+1 or sale.status!='CONFIRMED':raise ValidationError('Esta correção já foi executada; reabra a venda.')
        return sale
    if sale.status!='CONFIRMED' or sale.revision!=revision:raise ValidationError('A venda mudou ou não está confirmada. Reabra a página.')
    if agro:
        check_agro_links(sale)
        if agro_plan and values['commission'] != sale.commission:
            raise ValidationError('Comissão calculada pela regra do parceiro da Agro.')
    if location_id != sale.location_id and not agro:
        from .supply_postings import require_unposted
        require_unposted(match__origin__consumption__item__sale=sale)
    channel = SalesChannel.objects.filter(pk=channel_id,company_id=sale.company_id).first()
    location = StockLocation.objects.filter(pk=location_id).first()
    if not channel or (channel_id != sale.channel_id and not channel.active):
        raise ValidationError('Selecione um canal ativo.')
    if not location or (location_id != sale.location_id and not location.active):
        raise ValidationError('Selecione um depósito ativo.')
    managed_plan = getattr(sale, 'commission_plan', None)
    if managed_plan and values['commission'] != sale.commission:
        raise ValidationError('Comissão controlada por parcelas: use Comissões → Ajustar comissão.')
    before=snapshot(sale)
    for name,value in values.items():setattr(sale,name,value)
    if sale.discount>sale.products_amount or sale.revenue<0:raise ValidationError('Desconto ou receita inválidos.')
    revenue_changed=any(before[name]!=str(getattr(sale,name)) for name in ('products_amount','discount','shipping_received'))
    if agro and revenue_changed:
        face = sale.products_amount - sale.discount + sale.shipping_received
        if agro_plan and face <= 0:
            raise ValidationError('Venda com comissão exige valor a receber positivo.')
        terms = agro_plan.contract.terms if agro_plan else sale.commission_installments
        if terms:
            from .installments import normalize_terms
            normalize_terms(terms, sale.date, face)
    if revenue_changed and FinancialTitle.objects.filter(sale=sale).exists():
        raise ValidationError('Esta venda possui recebível histórico. A receita exige conciliação específica; taxas e frete pago podem ser corrigidos.')
    # Use the historic tax terms, never silently replace them with today's rate.
    if tax_mode=='keep' and revenue_changed and (not sale.tax_snapshot.get('override') or sale.tax_snapshot.get('correction_mode')=='rate'):
        terms=dict(sale.tax_snapshot)
        if terms.get('rate') is None:raise ValidationError('Imposto histórico sem alíquota; revisão específica necessária.')
        base=sale.revenue if terms['base_type']=='REVENUE' else sale.products_amount-sale.discount
        terms['base_amount']=str(base);sale.tax_snapshot=terms
        sale.tax_amount=(base*Decimal(terms['rate'])/100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    if tax_mode!='keep':
        terms=dict(sale.tax_snapshot)
        base_type=terms.get('base_type')
        if tax_mode=='rate' and base_type not in ('REVENUE','PRODUCTS'):
            raise ValidationError('Venda sem base tributária histórica. Informe o valor do imposto diretamente.')
        base=sale.revenue if base_type=='REVENUE' else sale.products_amount-sale.discount
        terms.update(override=True,correction_mode=tax_mode,reason=reason,base_amount=str(base))
        if tax_mode=='rate':
            terms['rate']=str(tax_rate)
            sale.tax_amount=(base*tax_rate/100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        else:
            terms['rate']=None
            sale.tax_amount=tax_amount
        sale.tax_snapshot=terms
    if location_id != sale.location_id:
        sale.stock_operation = relocate(sale, location, actor, key, reason)
    sale.channel = channel
    sale.location = location
    if agro_plan:
        from apps.commissions.agro import calculate
        sale.commission = calculate(sale, agro_plan.contract)
    elif managed_plan:
        from apps.commissions.services import sync_sale_values
        sync_sale_values(sale,actor,reason,prior_tax=before)
    after=snapshot(sale)
    if before==after:raise ValidationError('Nenhum valor, canal ou depósito foi alterado.')
    after['tax_correction_request']=tax_request
    if agro and not agro_plan and sale.commission != Decimal(before['commission']):
        after['commission_trigger'] = 'MANUAL_COST'
    entry=SaleCorrection.objects.create(company_id=sale.company_id,key=key,sale=sale,actor=actor,reason=reason,before_revision=revision,before=before,after=after)
    if connection.vendor=='postgresql':
        with connection.cursor() as cursor:cursor.execute("SELECT set_config('mvet.sale_correction', %s, true)",[str(key)])
    try:
        sale.revision+=1;sale.save(update_fields=[*SNAPSHOT_FIELDS,'channel','location','stock_operation','revision'])
    finally:
        if connection.vendor=='postgresql':
            with connection.cursor() as cursor:cursor.execute("SELECT set_config('mvet.sale_correction', '', true)")
    if agro_plan:
        from apps.commissions.agro_obligations import reconcile_sale
        reconcile_sale(sale, actor, reason)
    audit(actor,sale,'correct_sale_values',before,dict(after,reason=reason,correction_id=entry.pk))
    return sale
