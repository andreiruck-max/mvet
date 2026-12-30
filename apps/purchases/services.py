"""Acquisition, obligations and physical receipt are separate atomic transitions."""
from decimal import Decimal, ROUND_HALF_UP, ROUND_FLOOR
from uuid import UUID
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone
from apps.core.models import Company
from apps.core.services import require, audit
from apps.products.models import Product
from apps.inventory.models import StockLocation, StockOperation
from apps.inventory.services import domain_lock, number, QTY, MONEY, quant, _fingerprint, _date, _apply, prior_local_average, _require_owner, validate_operation_owner
from .models import Supplier, Purchase, PurchaseItem, PurchaseInstallment

CENT=Decimal('0.01')
FIELDS=['account','acquisition_kind','supplier','document','series','date','location','discount','freight','external_freight','other_costs','notes']

def normalized_document(value):
    value=value.strip().upper()
    return str(int(value)) if value.isdecimal() else value

def allocation(subtotals,total):
    """Largest remainder allocation in cents: nonnegative and exactly conservative."""
    basis=sum(subtotals,Decimal('0'))
    if basis==0:
        if total:raise ValidationError('Não é possível ratear custos sobre itens com valor total zero.')
        return [Decimal('0.00') for _ in subtotals]
    cents=total/CENT
    exact=[cents*value/basis for value in subtotals]
    whole=[value.to_integral_value(rounding=ROUND_FLOOR) for value in exact]
    remaining=int(cents-sum(whole))
    order=sorted(range(len(subtotals)),key=lambda i:(-(exact[i]-whole[i]),i))
    for i in order[:remaining]:whole[i]+=1
    return [value*CENT for value in whole]

def snapshot(purchase):
    return {**{field:str(getattr(purchase,field)) for field in FIELDS},'status':purchase.status,'total':str(purchase.total),'revision':purchase.revision,'items':list(purchase.items.values('product_id','sku_snapshot','name_snapshot','moves_stock','category_snapshot','credit_evidence')),'quantities_costs':[(str(i.quantity),str(i.unit_cost),str(i.allocated_total),str(i.nonstock_total),str(i.discount),i.ncm,str(i.ipi),str(i.st),str(i.difal),str(i.invoice_st),str(i.invoice_other_tax),str(i.recoverable_tax),i.fiscal_components) for i in purchase.items.all()],'installments':[(i.number,str(i.due_date),str(i.amount),i.notes) for i in purchase.installments.all()]}

def validate_credit_policy(company_id, references):
    if not references:
        return ''
    if any(not ref.strip() for ref in references):
        raise ValidationError('Informe a referência do comprovante de cada item com crédito recuperável.')
    policy = Company.objects.select_for_update().values_list('purchase_credit_policy', flat=True).get(pk=company_id)
    if not policy.strip():
        raise ValidationError('Crédito recuperável exige regra contábil configurada para o CNPJ comprador.')
    return policy


def validate_active(purchase):
    if not Supplier.objects.filter(pk=purchase.supplier_id,active=True).exists():raise ValidationError('Fornecedor inativo.')
    if not StockLocation.objects.filter(pk=purchase.location_id,active=True).exists():raise ValidationError('Estoque de destino inativo.')
    if not Company.objects.get(pk=purchase.company_id).cutover_date<=purchase.date<=timezone.localdate():raise ValidationError('Data da compra deve estar entre o corte e hoje.')

def reconciliation_message(expected, actual, label='Total das parcelas'):
    from django.utils.formats import number_format
    money=lambda value:number_format(value, decimal_pos=2, force_grouping=True)
    difference=actual-expected
    direction='a mais' if difference>0 else 'a menos'
    return f'{label}: R$ {money(actual)}; total da nota: R$ {money(expected)}. Divergência: R$ {money(abs(difference))} {direction}.'

def validate_schedule(purchase):
    installments=list(purchase.installments.all())
    if sum((i.amount for i in installments),Decimal('0'))!=purchase.total:raise ValidationError(reconciliation_message(purchase.total,sum((i.amount for i in installments),Decimal('0'))))
    if any(i.due_date<purchase.date for i in installments):raise ValidationError('Vencimento não pode ser anterior à compra.')

@transaction.atomic
def save_supplier(*,actor,data,pk=None):
    _require_owner(1, actor)
    require(actor,'core.manage_suppliers')
    require(actor,'core.operate_purchases')
    return _save_directory_entry(actor, data, pk)


def _save_directory_entry(actor, data, pk, *, shared=False):
    domain_lock()
    obj=Supplier.objects.select_for_update().get(pk=pk) if pk else Supplier()
    before={k:str(getattr(obj,k)) for k in data}
    allowed={'legal_name','trade_name','document','contact','phone','email','notes','active'}
    if shared:
        allowed.remove('notes')
    if set(data)-allowed:raise ValidationError('Campo de fornecedor inválido.')
    for key,value in data.items():setattr(obj,key,value)
    obj.document=''.join(c for c in obj.document if c not in './- ')
    if obj.document and (not obj.document.isascii() or not obj.document.isdecimal() or len(obj.document) not in {11,14}):raise ValidationError('Informe CPF com 11 ou CNPJ com 14 dígitos, ou deixe vazio.')
    obj.full_clean();obj.save();audit(actor,obj,'save_supplier',before,{k:str(getattr(obj,k)) for k in allowed})
    return obj

@transaction.atomic
def save_draft(*,actor,key,data,items,installments,purchase_id=None,revision=0,company_id=1):
    _require_owner(company_id, actor)
    return _save_draft(actor=actor,key=key,data=data,items=items,installments=installments,
                       purchase_id=purchase_id,revision=revision,company_id=company_id)


def _save_draft(*,actor,key,data,items,installments,company_id,purchase_id=None,revision=0,
                st_by_ncm='', difal_by_ncm=''):
    # Called inside the manual or fiscal entry point's atomic transaction.
    require(actor,'core.operate_purchases');domain_lock()
    try:key=UUID(str(key))
    except (ValueError,TypeError):raise ValidationError('Identificador de envio inválido.')
    identity = [actor.pk,{k:str(v.pk if hasattr(v,'pk') else v) for k,v in data.items()},items,installments]
    if st_by_ncm or difal_by_ncm:
        identity.extend([st_by_ncm, difal_by_ncm])
    fingerprint = _fingerprint(identity)
    if purchase_id is None:
        existing=Purchase.objects.filter(company_id=company_id,key=key).first()
        if existing:
            if existing.fingerprint!=fingerprint:raise ValidationError('Envio já utilizado com outros dados.')
            return existing
        purchase=Purchase(company_id=company_id,key=key,fingerprint=fingerprint,created_by=actor);before={}
    else:
        purchase=Purchase.objects.select_for_update().get(company_id=company_id,pk=purchase_id)
        from apps.sales.supply_postings import require_unposted
        require_unposted(match__purchase=purchase)
        if purchase.status == 'DRAFT' and purchase.installments.filter(financial_title__isnull=False).exists():
            raise ValidationError('Esta NF já tem parcelas lançadas. Para invalidá-la, cancele a compra.')
        if purchase.status!='DRAFT':raise ValidationError('Somente rascunhos podem ser editados.')
        if purchase.revision!=revision:raise ValidationError('A compra mudou em outra sessão. Reabra a edição.')
        before=snapshot(purchase)
    if not items or len(items)>100 or len(installments)>120:raise ValidationError('Informe de 1 a 100 itens e no máximo 120 parcelas.')
    data = {'account':purchase.account,'acquisition_kind':'NORMAL','external_freight':Decimal(purchase.external_freight),**data}
    for field in FIELDS:setattr(purchase,field,data[field])
    if purchase.acquisition_kind not in ('NORMAL','BONUS'):raise ValidationError('Tipo de entrada inválido.')
    purchase.document=normalized_document(purchase.document);purchase.series=normalized_document(purchase.series)
    validate_active(purchase)
    if purchase.account_id:
        from apps.finance.models import FinancialAccount
        if not FinancialAccount.objects.filter(pk=purchase.account_id,company_id=company_id,active=True).exists():
            raise ValidationError('Conta prevista inativa ou indisponível para esta empresa.')
    for field in ['discount','freight','external_freight','other_costs']:number(getattr(purchase,field),CENT,zero=True)
    # Legacy callers retain stock movement by default. Extended rows carry explicit treatment.
    items=[dict(product_id=i[0],quantity=i[1],unit_cost=i[2],moves_stock=True) if not isinstance(i,dict) else dict(i) for i in items]
    if purchase_id:
        originals = {i.pk:i for i in purchase.items.all()}
        verified = {pk for pk,i in originals.items() if i.fiscal_components and not (company_id == 2 and purchase.source == 'manual')}
        seen = set()
        for item in items:
            pk = item.get('original_line')
            if pk is None:
                continue
            if pk not in originals or pk in seen:
                raise ValidationError('Linha fiscal duplicada ou de outro rascunho.')
            seen.add(pk)
            original = originals[pk]
            if pk in verified:
                if any(item.get(k) != getattr(original,k) for k in ('quantity','unit_cost','product_id')):
                    raise ValidationError('Produto, quantidade e preço da linha fiscal devem corresponder ao XML de origem.')
                item['fiscal_components'] = original.fiscal_components
                for key in ('ncm','ipi','invoice_st','invoice_other_tax','discount'):
                    if item.get(key) != getattr(original,key):
                        raise ValidationError('NCM, desconto e tributos incluídos na NF devem permanecer na própria linha fiscal.')
        if verified - seen:
            raise ValidationError('A edição deve preservar todas as linhas fiscais do rascunho.')
    products={p.pk:p for p in Product.objects.filter(pk__in=[i.get('product_id') for i in items],active=True,kind='SIMPLE')}
    if purchase_id and hasattr(purchase, 'bling_import'):
        original = purchase.bling_import.approved_source.get('items', [])
        if any('fiscal_price' in row for row in original):
            if len(original) != len(items):
                raise ValidationError('Preserve as linhas da NF com preços fiscais de alta precisão.')
            for row, line in zip(original, items):
                if 'fiscal_price' in row:
                    if line['quantity'] != Decimal(row['quantity']) or line['unit_cost'] != Decimal(row['price']):
                        raise ValidationError('Preserve quantidade e preço fiscal da NF importada.')
                    line['fiscal_components'] = {**row.get('fiscal_components', {}),
                        **{k: row[k] for k in ('fiscal_price', 'fiscal_gross', 'rounding_delta')}}
    subtotals=[];net_subtotals=[]
    from apps.expenses.models import ChartOfAccount
    from apps.expenses.services import category_path
    for item in items:
        pid,qty,cost=item.get('product_id'),item['quantity'],item['unit_cost']
        stock=item.get('moves_stock',True)
        if not isinstance(stock,bool):raise ValidationError('Tratamento de estoque inválido.')
        item['moves_stock']=stock
        item['category_snapshot']={}
        if stock and item.get('category_id'):raise ValidationError('Categoria de despesa é apenas para itens sem estoque.')
        if not stock:
            require(actor,'core.operate_expenses')
            from .expense_classification import validate_competence
            validate_competence(item.get('expense_date'), company_id)
            if not str(item.get('name') or (products[pid].name if pid in products else '')).strip():raise ValidationError('Informe a descrição do item sem estoque.')
            if item.get('category_id'):
                category=ChartOfAccount.objects.filter(pk=item['category_id'],company_id=company_id,postable=True).exclude(nature__in=['REVENUE','DEPRECIATION','GROUP']).first()
                if not category:raise ValidationError('Categoria inválida para item sem estoque.')
                item['category_snapshot']=category_path(category,expense=False,company_id=company_id)
        number(qty,QTY);number(cost,MONEY,zero=True)
        if (stock or pid is not None) and pid not in products:raise ValidationError('Compra exige produtos simples ativos. Kits virtuais não são recebidos.')
        subtotal=(qty*cost).quantize(CENT,rounding=ROUND_HALF_UP)
        components = item.get('fiscal_components', {})
        if 'fiscal_price' in components:
            from decimal import localcontext
            with localcontext() as context:
                context.prec = 40
                original_price = Decimal(components['fiscal_price'])
                subtotal = (qty * original_price).quantize(CENT, rounding=ROUND_HALF_UP)
            if original_price.quantize(MONEY, rounding=ROUND_HALF_UP) != cost or subtotal != Decimal(components['fiscal_gross']):
                raise ValidationError('Preço ou total fiscal incompatível com a linha importada.')
        item['discount']=number(item.get('discount',Decimal('0')),CENT,zero=True)
        item['ncm']=str(item.get('ncm') or '').strip()
        item['credit_evidence'] = (item.get('credit_evidence') or '').strip()
        if item['ncm'] and (len(item['ncm'])!=8 or not item['ncm'].isascii() or not item['ncm'].isdecimal()):
            raise ValidationError('NCM do item deve ter 8 dígitos.')
        for tax in ('ipi','st','difal','invoice_st','invoice_other_tax','recoverable_tax'):
            item[tax]=number(item.get(tax,Decimal('0')),CENT,zero=True)
        if item['discount']>subtotal:raise ValidationError('Desconto do item não pode exceder seu subtotal.')
        subtotals.append(subtotal)
        net_subtotals.append(subtotal-item['discount'])
    if st_by_ncm or difal_by_ncm:
        from apps.integrations.purchase_services import allocate_ncm_taxes, parse_ncm_taxes
        if purchase.acquisition_kind == 'BONUS':
            raise ValidationError('Bonificação não admite rateio de tributos externos.')
        for line, net in zip(items, net_subtotals):
            line['net_basis'] = net
        allocate_ncm_taxes(items, parse_ncm_taxes(st_by_ncm, 'ICMS-ST'), 'st')
        allocate_ncm_taxes(items, parse_ncm_taxes(difal_by_ncm, 'DIFAL'), 'difal')
    validate_credit_policy(company_id, [item['credit_evidence'] for item in items if item['recoverable_tax']])
    purchase.products_total=sum(subtotals,Decimal('0'))
    net_total=sum(net_subtotals,Decimal('0'))
    if purchase.discount>net_total:raise ValidationError('Desconto geral não pode exceder o total após os descontos dos itens.')
    ipi_total=sum((item['ipi']+item['invoice_st']+item['invoice_other_tax'] for item in items),Decimal('0.00'))
    purchase.total=net_total-purchase.discount+purchase.freight+purchase.other_costs+ipi_total
    if purchase.acquisition_kind=='BONUS':
        if purchase.discount or purchase.freight or purchase.external_freight or purchase.other_costs or installments or any(i[tax] for i in items for tax in ('st','difal','recoverable_tax')):raise ValidationError('Bonificação não gera parcelas nem custos pagos. Registre custos cobrados separadamente.')
        if any(not i['moves_stock'] for i in items):raise ValidationError('Bonificação exige itens destinados ao estoque.')
        purchase.total=Decimal('0.00')
    # The supplier invoice includes IPI; ST/DIFAL assessed on entry are separate obligations.
    # Allocate only general invoice charges; keep each line's IPI/ST/DIFAL on that same SKU.
    def direct_charges(line):
        components = line.get('fiscal_components', {})
        if not isinstance(components, dict):
            raise ValidationError('Componentes fiscais inválidos.')
        try:
            return [number(Decimal(str(components.get(k, 0))),CENT,zero=True)
                    for k in ('freight','insurance','other')]
        except ArithmeticError:
            raise ValidationError('Valor inválido nos componentes fiscais.') from None
    charges = [direct_charges(i) for i in items]
    if sum((f for f,_,_ in charges),Decimal(0)) > purchase.freight or sum((s+o for _,s,o in charges),Decimal(0)) > purchase.other_costs:
        raise ValidationError('Frete ou despesas da NF menores que o valor já atribuído nas linhas do XML.')
    direct = [sum(values) for values in charges]
    direct_total=sum(direct,Decimal(0))
    allocated=allocation(net_subtotals,net_total-purchase.discount+purchase.freight+purchase.other_costs-direct_total)
    allocated=[value+charge for value,charge in zip(allocated,direct)]
    allocated=[value+item['ipi']+item['invoice_st']+item['invoice_other_tax']+item['st']+item['difal']-item['recoverable_tax'] for value,item in zip(allocated,items)]
    if purchase.acquisition_kind=='BONUS':allocated=[Decimal('0.00') for _ in items]
    if any(value<0 for value in allocated):raise ValidationError('Crédito tributário não pode exceder o custo da linha.')
    if purchase.external_freight:
        # Carrier freight increases the inventory value only; never the supplier debt.
        stock_basis=[value if item['moves_stock'] else Decimal('0') for item,value in zip(items,net_subtotals)]
        shares=allocation(stock_basis,purchase.external_freight)
        allocated=[base+share for base,share in zip(allocated,shares)]
    for due,amount,notes in installments:
        number(amount,CENT)
        if due<purchase.date:raise ValidationError('Vencimento anterior à compra.')
        if len(notes)>500:raise ValidationError('Observação da parcela excede 500 caracteres.')
    # Optional in draft; confirmation requires full and exact schedule.
    if installments and sum((i[1] for i in installments),Decimal('0'))!=purchase.total:raise ValidationError(reconciliation_message(purchase.total,sum((i[1] for i in installments),Decimal('0'))))
    if purchase_id and hasattr(purchase,'bling_import') and purchase.acquisition_kind=='NORMAL':
        fiscal_total=Decimal(purchase.bling_import.approved_source['total'])
        if purchase.total!=fiscal_total:raise ValidationError(reconciliation_message(fiscal_total,purchase.total,'Composição fiscal do rascunho'))
    purchase.revision+=1
    purchase.full_clean(exclude=['received_date','receipt','reversal','confirmed_by','received_by','cancelled_by','confirmed_at','received_at','cancelled_at'])
    purchase.save();purchase.items.all().delete();purchase.installments.all().delete()
    for item,subtotal,value in zip(items,subtotals,allocated):
        p=products.get(item.get('product_id'));stock=item['moves_stock'];qty=item['quantity']
        obj=PurchaseItem(company_id=company_id,purchase=purchase,product=p,quantity=qty,unit_cost=item['unit_cost'],subtotal=subtotal,discount=item['discount'],
            ncm=item['ncm'],ipi=item['ipi'],st=item['st'],difal=item['difal'],invoice_st=item['invoice_st'],invoice_other_tax=item['invoice_other_tax'],recoverable_tax=item['recoverable_tax'],fiscal_components=item.get('fiscal_components',{}),
            credit_evidence=item['credit_evidence'],
            moves_stock=stock,allocated_total=value if stock else Decimal('0'),nonstock_total=Decimal('0') if stock else value,
            expense_date=item.get('expense_date') if not stock else None,category_id=item.get('category_id'),category_snapshot=item['category_snapshot'],
            landed_unit_cost=quant(value/qty) if stock else Decimal('0'),sku_snapshot=p.sku if p else '',name_snapshot=p.name if p else item['name'])
        obj.full_clean(exclude=['movement']);obj.save()
    for index,(due,amount,notes) in enumerate(installments,1):PurchaseInstallment.objects.create(company_id=company_id,purchase=purchase,number=index,due_date=due,amount=amount,notes=notes)
    audit(actor,purchase,'save_purchase_draft',before,snapshot(purchase));return purchase

def validate_bling_buyer(purchase):
    from apps.integrations.models import PurchaseInvoiceImport
    if PurchaseInvoiceImport.objects.filter(purchase=purchase, buyer_check=PurchaseInvoiceImport.BuyerCheck.MISMATCH).exists():
        raise ValidationError('O XML do Bling não identifica esta empresa como compradora. Revise a nota antes de prosseguir.')


def is_internal_stock_purchase(purchase):
    # Use the same fiscal identities as the PostgreSQL transition guard.
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT mvet3_internal_stock_purchase(id, company_id, supplier_id, supplier_document_snapshot)
            FROM purchases_purchase WHERE id = %s
        """, [purchase.pk])
        return cursor.fetchone()[0]


def validate_external_receipt(purchase):
    validate_bling_buyer(purchase)
    if is_internal_stock_purchase(purchase):
        raise ValidationError('Esta nota exige o fluxo de fornecimento entre empresas para os itens de estoque.')


@transaction.atomic
def confirm(*,actor,purchase_id,revision):
    require(actor,'core.confirm_purchases')
    require(actor,'core.operate_purchases');domain_lock()
    p=Purchase.objects.select_for_update().get(company_id=_require_owner(1, actor),pk=purchase_id)
    return _confirm_locked(p, actor, revision)


def _confirm_locked(p, actor, revision):
    if p.status in {'ORDERED','RECEIVED'}:return p
    if p.status!='DRAFT':raise ValidationError('Compra cancelada não pode ser confirmada.')
    if p.revision!=revision:raise ValidationError('A compra mudou. Revise antes de confirmar.')
    validate_external_receipt(p)
    validate_active(p);validate_schedule(p)
    if not p.items.exists():raise ValidationError('Compra sem itens.')
    if p.items.filter(moves_stock=True,product__active=False).exists():raise ValidationError('Produto inativo.')
    if p.items.filter(moves_stock=False).exists():require(actor,'core.operate_expenses')
    credit_references = list(p.items.filter(recoverable_tax__gt=0).values_list('credit_evidence', flat=True))
    credit_policy = validate_credit_policy(p.company_id, credit_references)
    p.status='ORDERED';p.confirmed_by=actor;p.confirmed_at=timezone.now();p.revision+=1;p.save()
    from apps.finance.services import _book_purchase_installments, create_purchase_titles
    if p.company_id == 2:
        if len(_book_purchase_installments(p, actor)) != p.installments.count():
            raise ValidationError('Já existe título associado à parcela deste rascunho.')
    else:
        create_purchase_titles(p,actor)
    confirmed = {'status': p.status, 'total': str(p.total), 'installments': p.installments.count()}
    if credit_policy:
        confirmed['purchase_credit_policy'] = credit_policy
    audit(actor, p, 'confirm_purchase', {'status': 'DRAFT'}, confirmed)
    return p

@transaction.atomic
def receive(*,actor,purchase_id,date,revision):
    require(actor,'core.receive_purchases')
    require(actor,'core.operate_purchases');domain_lock()
    p=Purchase.objects.select_for_update().get(company_id=_require_owner(1, actor),pk=purchase_id)
    return _receive_locked(p, actor, date, revision)


def _receive_locked(p, actor, date, revision):
    if p.status=='RECEIVED':return p
    if p.status!='ORDERED':raise ValidationError('Confirme a compra antes de receber.')
    if p.revision!=revision:raise ValidationError('A compra mudou. Revise antes de receber.')
    validate_external_receipt(p)
    validate_active(p);validate_schedule(p)
    if date<p.date:raise ValidationError('Recebimento não pode ser anterior à compra.')
    items=list(p.items.filter(moves_stock=True).order_by('product_id','pk'))
    products={product.pk:product for product in Product.objects.select_for_update().filter(pk__in=[i.product_id for i in items]).order_by('pk')}
    if not p.items.exists() or any(not product.active or product.kind!='SIMPLE' for product in products.values()):raise ValidationError('Itens inválidos ou inativos.')
    from apps.inventory.services import _check_stock_date
    _check_stock_date(date, products.values(), company_id=p.company_id)
    op=StockOperation.objects.create(company_id=p.company_id, kind='PUR_RECEIPT',date=date,actor=actor,reason=f'Compra {p.document}/{p.series}',fingerprint=_fingerprint(['purchase',p.pk])) if items else None
    for item in items:
        item.movement=_apply(op,products[item.product_id],p.location,item.quantity,item.allocated_total,unit_cost=item.landed_unit_cost)
        item.save(update_fields=['movement'])
    p.status='RECEIVED';p.receipt=op;p.received_by=actor;p.received_at=timezone.now();p.received_date=date;p.revision+=1;p.save()
    audit(actor,p,'receive_purchase',{'status':'ORDERED'},{'status':p.status,'operation':op.pk if op else None,'date':str(date),'total':str(p.total)})
    return p

@transaction.atomic
def confirm_and_receive(*, actor, purchase_id, date, revision):
    """The commitment and the receipt either both succeed or neither is posted."""
    owner = _require_owner(1, actor)
    for perm in ('core.operate_purchases', 'core.confirm_purchases', 'core.receive_purchases'):
        require(actor, perm)
    domain_lock()
    purchase = Purchase.objects.select_for_update().get(company_id=owner, pk=purchase_id)
    if purchase.status == 'RECEIVED':
        if purchase.received_date != date:
            when = purchase.received_date.strftime(' em %d/%m/%Y') if purchase.received_date else ''
            raise ValidationError(f'Esta compra já foi recebida{when}. A data original foi preservada.')
        return purchase
    if purchase.revision != revision:
        raise ValidationError('A compra mudou. Reabra o rascunho antes de confirmar o recebimento.')
    purchase = confirm(actor=actor, purchase_id=purchase.pk, revision=revision)
    return receive(actor=actor, purchase_id=purchase.pk, date=date, revision=purchase.revision)


@transaction.atomic
def cancel(*,actor,purchase_id,reason):
    require(actor,'core.cancel_purchases')
    require(actor,'core.operate_purchases')
    if not reason.strip() or len(reason)>500:raise ValidationError('Informe motivo de até 500 caracteres.')
    domain_lock();p=Purchase.objects.select_for_update().get(company_id=_require_owner(1, actor),pk=purchase_id)
    from apps.sales.supply_postings import require_unposted
    require_unposted(match__purchase=p)
    if p.status=='CANCELLED':return p
    if p.tax_obligations.filter(title__status='OPEN').exists():
        raise ValidationError('Existe obrigação fiscal vinculada. Revise os tributos externos antes de cancelar a compra.')
    from apps.finance.services import cancel_origin
    cancel_origin(actor,reason,purchase_installment__purchase=p)
    previous=p.status
    if previous=='RECEIVED' and p.receipt_id:
        validate_operation_owner(p.receipt,p.company_id)
        moves=list(p.receipt.movements.select_related('location').order_by('-pk'))
        products={product.pk:product for product in Product.objects.select_for_update().filter(pk__in=[m.product_id for m in moves]).order_by('pk')}
        for product in products.values():
            latest=product.movements.filter(company_id=p.company_id,operation__reversal__isnull=True).exclude(operation__kind='REVERSAL').order_by('-pk').first()
            if latest.operation_id!=p.receipt_id:raise ValidationError('Há movimentos posteriores nos produtos. Não é seguro desfazer este recebimento. Regularize as operações posteriores antes do cancelamento.')
        today=timezone.localdate();_date(today,products.values(),company_id=p.company_id)
        op=StockOperation.objects.create(company_id=p.company_id, kind='PUR_RETURN',date=today,actor=actor,reason=reason,fingerprint=_fingerprint(['cancel_purchase',p.pk]),reversal_of=p.receipt)
        for move in moves:_apply(op,products[move.product_id],move.location,-move.quantity,-(move.value+move.cost_variance),variance_override=-move.cost_variance,average_override=move.before_average,unit_cost=move.unit_cost,local_average_override=prior_local_average(move))
        p.reversal=op
    # Payment services in Phase 5 must block/reverse settled installments first.
    p.installments.filter(company_id=p.company_id, status='PENDING').update(status='CANCELLED')
    p.status='CANCELLED';p.cancelled_by=actor;p.cancelled_at=timezone.now();p.cancellation_reason=reason;p.revision+=1;p.save()
    audit(actor,p,'cancel_purchase',{'status':previous},{'status':p.status,'reason':reason,'reversal':p.reversal_id});return p


@transaction.atomic
def create_tax_obligation(*,actor,purchase_id,kind,counterparty,due_date,account=None,company_id=1,revision=None):
    """One independently payable tax per kind and invoice; never settle it here."""
    from uuid import uuid4
    from .models import PurchaseTaxObligation
    from apps.finance.services import _create_title
    if company_id == 2:
        from apps.expenses.services import require_owner
        require_owner(actor, 2, 'core.operate_purchases','core.view_finance',
                      'core.operate_finance','core.create_financial_titles')
        owner = 2
    else:
        owner = _require_owner(company_id, actor)
    for perm in ('core.operate_purchases','core.operate_finance','core.create_financial_titles'):
        require(actor,perm)
    domain_lock()
    purchase=Purchase.objects.select_for_update().get(pk=purchase_id,company_id=owner)
    if owner == 2 and purchase.revision != revision:
        raise ValidationError('A compra mudou. Reabra a nota antes de gerar o tributo.')
    if purchase.status not in ('ORDERED','RECEIVED'):
        raise ValidationError('Confirme a compra antes de registrar a obrigação fiscal.')
    if kind not in ('ST','DIFAL'): raise ValidationError('Tributo inválido.')
    existing=purchase.tax_obligations.filter(kind=kind,company_id=owner).select_related('title').first()
    if existing:
        if owner == 2 and (existing.title.status != 'OPEN' or existing.title.due_date != due_date
                           or existing.title.account_id != getattr(account, 'pk', None)
                           or existing.title.counterparty != counterparty.strip()):
            raise ValidationError('Já existe título para este tributo. Confira o histórico da compra.')
        return existing.title
    validate_bling_buyer(purchase)
    counterparty=counterparty.strip()
    if not counterparty: raise ValidationError('Informe o credor fiscal.')
    if account is not None and account.company_id != owner: raise ValidationError('Conta prevista de outra empresa.')
    amount=sum((getattr(i,kind.lower()) for i in purchase.items.all()),Decimal(0))
    if amount<=0: raise ValidationError('Esta compra não possui esse tributo externo.')
    title=_create_title(actor=actor,key=uuid4(),source='purchase_tax',company_id=owner,
        data=dict(direction='PAY',description=f'{kind} externo · compra {purchase.document}/{purchase.series}',
                  counterparty=counterparty,date=purchase.date,due_date=due_date,amount=amount,account=account,
                  category='PRINCIPAL',notes='Tributo da aquisição. Independente do título do fornecedor.'))
    PurchaseTaxObligation.objects.create(company_id=owner,purchase=purchase,kind=kind,title=title)
    audit(actor,purchase,'create_purchase_tax_obligation',{},dict(kind=kind,title=title.pk,amount=str(amount),company=owner))
    return title


def _cancel_agro_locked(order, actor, reason):
    """The caller locks the Agro purchase and, for imports, its Bling origin."""
    from apps.finance.models import FinancialTitle
    from apps.finance.services import _cancel_titles
    from apps.sales.supply_postings import require_unposted

    reason = reason.strip()
    if not reason or len(reason) > 500:
        raise ValidationError('Informe o motivo do cancelamento em até 500 caracteres.')
    require_unposted(match__purchase=order)
    if order.tax_obligations.filter(title__status='OPEN').exists():
        raise ValidationError('Revise as obrigações fiscais antes de cancelar a compra.')
    terms = list(order.installments.select_for_update().order_by('pk'))
    titles = FinancialTitle.objects.filter(company_id=2, source='purchase',
                                           purchase_installment__purchase=order)
    if order.status == 'DRAFT':
        if order.source != 'manual' or order.installments.filter(financial_title__isnull=False).exists():
            raise ValidationError('Confira a origem e os vínculos do rascunho.')
    elif order.acquisition_kind == 'BONUS':
        if terms or order.total:
            raise ValidationError('Bonificação com obrigação financeira. Revise a origem.')
    elif not terms or any(t.company_id != 2 for t in terms) or titles.count() != len(terms):
        raise ValidationError('Confira o vínculo das parcelas e dos títulos da Agro.')
    _cancel_titles(actor, titles, reason)
    previous = order.status
    if previous == 'RECEIVED':
        order.reversal = _reverse_agro_receipt(order, actor, reason)
    order.installments.filter(company_id=2, status='PENDING').update(status='CANCELLED')
    order.status = 'CANCELLED'
    order.cancelled_by = actor
    order.cancelled_at = timezone.now()
    order.cancellation_reason = reason
    order.revision += 1
    order.save()
    audit(actor, order, 'cancel_purchase', {'status': previous},
          {'status': order.status, 'reason': reason, 'reversal': order.reversal_id, 'company': 2})
    return order


def _reverse_agro_receipt(order, actor, reason):
    from apps.inventory.services import _check_stock_date
    receipt = order.receipt
    moves = list(receipt.movements.select_related('location').order_by('-pk'))
    if (receipt.company_id != 2 or receipt.kind != 'PUR_RECEIPT' or hasattr(receipt, 'reversal')
            or not moves or any(m.company_id != 2 or m.before_local_average is None for m in moves)
            or {m.pk for m in moves} != set(order.items.filter(moves_stock=True).values_list('movement_id', flat=True))):
        raise ValidationError('Confira a entrada original da Agro antes de cancelar.')
    products = {p.pk: p for p in Product.objects.select_for_update().filter(
        pk__in=[m.product_id for m in moves]).order_by('pk')}
    for product in products.values():
        latest = product.movements.filter(company_id=2, operation__reversal__isnull=True,
                                          operation__reversal_of__isnull=True).order_by('-pk').first()
        if not latest or latest.operation_id != receipt.pk:
            raise ValidationError(f'{product.sku} tem movimento posterior na Agro. Revise o estoque antes de cancelar.')
    today = timezone.localdate()
    _check_stock_date(today, products.values(), company_id=2)
    reversal = StockOperation.objects.create(company_id=2, kind='PUR_RETURN', date=today, actor=actor,
        reason=reason, fingerprint=_fingerprint(['cancel_purchase', order.pk]), reversal_of=receipt)
    for move in moves:
        _apply(reversal, products[move.product_id], move.location, -move.quantity,
               -(move.value + move.cost_variance), variance_override=-move.cost_variance,
               average_override=move.before_average, unit_cost=move.unit_cost,
               local_average_override=move.before_local_average)
    return reversal
