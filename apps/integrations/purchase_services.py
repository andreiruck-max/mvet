"""Assisted incoming NF-e import: stage first, create an editable draft only."""
import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.db import transaction
from apps.core.models import Company
from apps.core.services import require, audit
from apps.inventory.services import domain_lock, _fingerprint, _require_owner
from apps.purchases import services as purchases
from apps.products.models import Product
from .models import PurchaseInvoiceImport
from .normalization import normalize, text, decimal_text, monetary_field

CENT=Decimal('0.01')


def parse_ncm_taxes(raw, label):
    """Explicit tax amounts from accounting, keyed by NCM; never infer from NF total."""
    totals={}
    for line in str(raw or '').splitlines():
        line=line.strip()
        if not line:
            continue
        if line.count('=') != 1:
            raise ValidationError(f'{label}: informe uma linha por NCM no formato 85437092=510,82.')
        ncm,amount=(part.strip() for part in line.split('=',1))
        if len(ncm)!=8 or not ncm.isascii() or not ncm.isdecimal() or ncm in totals:
            raise ValidationError(f'{label}: NCM inválido ou repetido: {ncm}.')
        amount=amount.removeprefix('R$').strip()
        if not re.fullmatch(r'(?:[0-9]+(?:[,.][0-9]{1,2})?|[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{1,2})?)',amount):
            raise ValidationError(f'{label}: valor inválido no NCM {ncm}.')
        if ',' in amount or re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{3})+',amount):
            amount=amount.replace('.', '').replace(',', '.')
        try:
            value=Decimal(decimal_text(amount,2))
        except (InvalidOperation, ValidationError):
            raise ValidationError(f'{label}: valor inválido no NCM {ncm}.') from None
        totals[ncm]=value
    return totals


def allocate_ncm_taxes(items, totals, field):
    """Exact-cent allocation only among matching NCM lines, by net product value."""
    for ncm,amount in totals.items():
        indices=[idx for idx,item in enumerate(items) if item['ncm']==ncm]
        if not indices:
            raise ValidationError(f'{field.upper()}: NCM {ncm} não corresponde a nenhum item da nota.')
        basis=[items[idx]['net_basis'] for idx in indices]
        shares=purchases.allocation(basis,amount)
        for index,share in zip(indices,shares):
            items[index][field]=share


def normalize_purchase(payload, issuer):
    if not isinstance(payload, dict): raise ValidationError('Nota de entrada inválida.')
    key = text(payload.get('chaveAcesso'), 44)
    # Incoming third-party NF-e has the supplier's CNPJ in its access key.
    source = normalize(payload, key[6:20])
    source.pop('customer_name', None)  # Purchases retain their existing supplier projection.
    if source['type'] != '0': raise ValidationError('Somente notas de entrada podem gerar compras.')
    xml=payload.get('_xml_discounts') or {}
    for row,fields in zip(source['items'],xml.get('tax_items',[])):
        row['ncm'] = text(fields.get('ncm',''),8)
        row['ipi'] = monetary_field(fields.get('ipi',0), f"IPI do SKU {row['code'] or 'sem SKU'}")
    if xml.get('fiscal'):
        source['fiscal']=xml['fiscal']
        source['freight']=xml['fiscal']['vFrete']
        source['other_costs']=str(Decimal(xml['fiscal']['vSeg'])+Decimal(xml['fiscal']['vOutro']))
        for row,fields in zip(source['items'],xml['tax_items']):
            row.update({k:fields[k] for k in ('invoice_st','invoice_other_tax')})
            if fields.get('cfop'): row['cfop']=fields['cfop']
            row['fiscal_components']=fields
    contact = payload.get('contato') or {}
    if not isinstance(contact, dict): raise ValidationError('Fornecedor externo inválido.')
    document = ''.join(c for c in text(contact.get('numeroDocumento'), 30) if c not in './- ')
    if document and (not document.isascii() or not document.isdecimal() or len(document) not in (11, 14)):
        raise ValidationError('Documento do fornecedor inválido.')
    # Self-issued entries may identify the supplier only in contato.
    if key[6:20] != issuer and document and document != key[6:20]:
        raise ValidationError('Fornecedor diverge do emitente da chave fiscal.')
    source['supplier_document'] = document or (key[6:20] if key[6:20] != issuer else '')
    source['supplier_name'] = text(contact.get('nome'), 200)
    # Do not flag legacy imports as divergent merely by adding empty metadata.
    for local,external,limit in [('supplier_phone','telefone',40),('supplier_email','email',254),('supplier_trade_name','fantasia',240)]:
        value=text(contact.get(external),limit)
        if value:source[local]=value
    parcels = payload.get('parcelas') or []
    if not isinstance(parcels, list) or len(parcels) > 120: raise ValidationError('Parcelas inválidas.')
    source['installments'] = []
    for index, parcel in enumerate(parcels, 1):
        try:
            due = date.fromisoformat(str(parcel['data'])[:10])
            amount = monetary_field(parcel['valor'], f'parcelas[{index}].valor')
        except (KeyError, TypeError, ValueError): raise ValidationError('Parcela externa inválida.')
        source['installments'].append({'date': due.isoformat(), 'amount': amount})
    return source


def bonus_lines(source):
    rows = source.get('items', [])
    return bool(rows) and all(re.fullmatch(r'[123567]910', row.get('cfop') or '') for row in rows)


def eligible(source, *, reviewed=False, acquisition_kind='NORMAL'):
    if source['type'] != '0' or source['status'] not in ('5', '7'):
        raise ValidationError('A compra exige nota de entrada autorizada ou registrada no Bling.')
    if source['purpose'] not in ('', '1'):
        raise ValidationError('Nota complementar, ajuste ou devolução não pode gerar nova compra.')
    if acquisition_kind not in ('NORMAL','BONUS'):raise ValidationError('Tipo de entrada inválido.')
    # Original supplier CFOP may be outgoing; do not convert it to incoming silently.
    for row in source['items']:
        if row['type'] != 'P' or Decimal(row['quantity']) <= 0:
            raise ValidationError('Compra exige mercadorias com quantidade positiva.')
        if len(row['cfop']) != 4 or row['cfop'][0] not in '123567' or row['cfop'][1:] not in ({'910'} if acquisition_kind=='BONUS' else {'101','102','111','113','116','117','118','120','122','401','403','405'}):
            raise ValidationError('CFOP incompatível com o tipo de entrada. Para bonificação (x910), selecione Bonificação sem financeiro. Remessas, transferências e devoluções continuam bloqueadas.')


BUYER_ERROR = 'O XML não identifica esta empresa como compradora. Confira a nota e a conexão no Bling antes de importar.'


def buyer_check(evidence, connection):
    checks = PurchaseInvoiceImport.BuyerCheck
    if connection.company.cnpj and connection.company.cnpj != connection.issuer:
        return checks.MISMATCH
    if not evidence:
        return checks.UNKNOWN
    if evidence.get('inconsistent'):
        return checks.MISMATCH
    direction = evidence.get('direction')
    if direction and direction not in ('0', '1'):
        return checks.MISMATCH
    if direction == '0':
        return checks.MATCH if evidence['issuer'] == connection.issuer else checks.MISMATCH
    if evidence['issuer'] == connection.issuer:
        return checks.MISMATCH if direction else checks.UNKNOWN
    recipient = evidence.get('recipient')
    if evidence.get('other_recipient') or (recipient and recipient != connection.issuer):
        return checks.MISMATCH
    if direction == '1' and recipient == connection.issuer:
        return checks.MATCH
    return checks.UNKNOWN


@transaction.atomic
def stage(*, actor, connection, payload):
    from .bling import require_connection_owner
    require_connection_owner(actor, connection)
    require(actor, 'core.fetch_bling'); require(actor, 'core.operate_purchases'); domain_lock()
    external_id = text(payload.get('id'), 40) if isinstance(payload, dict) else ''
    if not external_id.isascii() or not external_id.isdecimal(): raise ValidationError('Identificador externo inválido.')
    obj = PurchaseInvoiceImport.objects.select_for_update().filter(connection=connection, external_id=external_id).first()
    evidence = buyer_check(payload.get('_xml_buyer'), connection)
    try:
        source = normalize_purchase(payload, connection.issuer)
    except ValidationError as exc:
        if obj:
            if obj.access_key == payload.get('chaveAcesso') and evidence == PurchaseInvoiceImport.BuyerCheck.MISMATCH:
                obj.buyer_check = evidence; obj.source = {}; obj.fingerprint = _fingerprint({})
                audit(actor, obj, 'bling_purchase_buyer_mismatch', after={'buyer_check': evidence})
            obj.error = BUYER_ERROR if obj.buyer_check == PurchaseInvoiceImport.BuyerCheck.MISMATCH else '; '.join(exc.messages)[:500]
            obj.discrepancy = bool(obj.purchase_id)
            obj.revision += 1; obj.save()
            return obj
        raise
    if obj and obj.access_key != source['key']:
        obj.error = 'Identificador externo retornou outra chave fiscal.'; obj.discrepancy = True
        obj.revision += 1; obj.save(); return obj
    if PurchaseInvoiceImport.objects.filter(connection=connection, access_key=source['key']).exclude(pk=obj.pk if obj else None).exists():
        raise ValidationError('Chave fiscal já consultada com outro identificador.')
    # On a self-issued entry the issuer is the buyer. The supplier is in dest.
    if source['key'][6:20] == connection.issuer:
        xml = payload.get('_xml_buyer') or {}
        supplier_cnpj = (xml.get('recipient') if evidence == PurchaseInvoiceImport.BuyerCheck.MATCH
                         and xml.get('direction') == '0' else None)
        # Retain an earlier identity only when the XML could not be read.
        # A newly read CPF or missing CNPJ supersedes the previous evidence.
        if not xml and obj:
            supplier_cnpj = obj.source.get('xml_supplier_cnpj')
        if supplier_cnpj:
            source['xml_supplier_cnpj'] = supplier_cnpj
    numbers = (payload.get('_xml_discounts') or {}).get('line_numbers', [])
    if numbers and source.get('fiscal') and evidence == PurchaseInvoiceImport.BuyerCheck.MATCH:
        seller = source.get('xml_supplier_cnpj') if source['key'][6:20] == connection.issuer else source['key'][6:20]
        # Preserve the accepted shape of older linked invoices on a fresh download.
        linked = obj.approved_source.get('items', []) if obj and obj.purchase_id else []
        track_lines = not linked or any('xml_line_number' in r.get('fiscal_components', {}) for r in linked)
        if (seller and track_lines and len(numbers) == len(source['items'])
                and Company.objects.exclude(pk=connection.company_id).filter(cnpj=seller).exists()):
            for row, line_number in zip(source['items'], numbers):
                row['fiscal_components']['xml_line_number'] = line_number
    if obj and not source.get('fiscal') and obj.source.get('fiscal'):
        # A missing optional download does not erase verified charges or resolve a known gap.
        previous = obj.source
        identity = lambda row: (row['code'],row['quantity'],row.get('fiscal_price', row['price']))
        same = (source['total']==previous['total'] and list(map(identity,source['items']))==list(map(identity,previous['items'])))
        source['fiscal'] = dict(previous['fiscal'])
        if same:
            for field in ('discount','freight','other_costs'):
                if field in previous: source[field]=previous[field]
            for row,old in zip(source['items'],previous['items']):
                for field in ('ncm','ipi','invoice_st','invoice_other_tax','cfop','fiscal_components','discount'):
                    if field in old: row[field]=old[field]
        else:
            issue='Os itens ou o total mudaram. Atualize a nota com um XML correspondente antes de importar.'
            source['fiscal']['issues'] = list(dict.fromkeys([*source['fiscal']['issues'],issue]))
    if not obj:
        obj = PurchaseInvoiceImport(connection=connection, external_id=external_id)
    # A transient failure to read the XML cannot clear a known mismatch.
    status = obj.buyer_check if evidence == PurchaseInvoiceImport.BuyerCheck.UNKNOWN else evidence
    blocked = status == PurchaseInvoiceImport.BuyerCheck.MISMATCH
    obj.access_key = source['key']; obj.number = source['number']; obj.series = source['series']
    obj.issued_on = date.fromisoformat(source['date'])
    snapshot = {} if blocked else source
    fingerprint = _fingerprint(snapshot)
    changed = bool(obj.pk and (obj.fingerprint != fingerprint or obj.buyer_check != status))
    if obj.purchase_id and changed: obj.discrepancy = True
    if changed: obj.revision += 1
    obj.buyer_check = status; obj.source = snapshot; obj.fingerprint = fingerprint
    obj.error = BUYER_ERROR if blocked else ''
    if not blocked:
        kind = 'BONUS' if connection.company_id == 2 and bonus_lines(source) else 'NORMAL'
        try: eligible(source, reviewed=True, acquisition_kind=kind)
        except ValidationError as exc: obj.error = '; '.join(exc.messages)[:500]
    obj.save()
    audit(actor, obj, 'bling_stage_purchase', after={'changed': changed, 'error': obj.error, 'buyer_check': status})
    return obj


@transaction.atomic
def create_draft(*, actor, invoice_id, revision, supplier, location, products, discount, freight, other_costs, installments, reviewed=False, acquisition_kind='NORMAL', treatments=None, supplier_data=None, external_freight=None, account=None, st_by_ncm='', difal_by_ncm=''):
    company_id = _require_owner(1, actor)
    require(actor, 'core.operate_purchases'); domain_lock()
    invoice = PurchaseInvoiceImport.objects.select_for_update().get(pk=invoice_id,connection__company_id=company_id)
    if invoice.buyer_check == PurchaseInvoiceImport.BuyerCheck.MISMATCH:
        raise ValidationError(BUYER_ERROR)
    if invoice.purchase_id:
        _require_owner(invoice.purchase.company_id, actor)
        return invoice.purchase
    if invoice.rejected: raise ValidationError('Nota rejeitada. Reabra antes de importar.')
    legacy_errors=('Compra exige mercadorias com código e quantidade positiva.','CFOP não identificado como aquisição/venda de mercadoria. Confira remessas, transferências e devoluções.')
    reviewable=invoice.error in legacy_errors or invoice.error.startswith('CFOP incompatível com o tipo de entrada.')
    if invoice.revision != revision or (invoice.error and not reviewable): raise ValidationError('Nota mudou ou possui erro. Reabra a conferência.')
    eligible(invoice.source, reviewed=reviewed,acquisition_kind=acquisition_kind)
    if supplier_data is not None:
        if supplier is not None:raise ValidationError('Selecione fornecedor existente ou cadastre um novo, não ambos.')
        supplier=purchases.save_supplier(actor=actor,data=supplier_data)
    if supplier is None:raise ValidationError('Selecione ou cadastre o fornecedor.')
    supplier.refresh_from_db()
    if invoice.source.get('xml_supplier_cnpj') and supplier.document != invoice.source['xml_supplier_cnpj']:
        raise ValidationError('CNPJ do fornecedor selecionado diverge da contraparte no XML de entrada própria.')
    if invoice.source['supplier_document'] and supplier.document != invoice.source['supplier_document']:
        raise ValidationError('CPF/CNPJ do fornecedor selecionado não corresponde à nota. Corrija o cadastro.')
    return _build_draft(actor=actor,invoice=invoice,supplier=supplier,location=location,products=products,
                        discount=discount,freight=freight,other_costs=other_costs,installments=installments,
                        acquisition_kind=acquisition_kind,treatments=treatments,external_freight=external_freight,
                        account=account,st_by_ncm=st_by_ncm,difal_by_ncm=difal_by_ncm)


@transaction.atomic
def agro_draft(*, actor, invoice_id, revision, location, selections=None, bonus=False, expenses=None,
               st_by_ncm='', difal_by_ncm='', ncms=None):
    invoice = _lock_agro_invoice(actor, invoice_id)
    if invoice.purchase_id:
        return invoice.purchase
    kind = 'BONUS' if bonus is True else 'NORMAL'
    _check_agro_source(invoice, revision, kind)
    if bonus and (st_by_ncm or difal_by_ncm):
        raise ValidationError('Bonificação não admite rateio de tributos externos.')
    return _import_agro_invoice(actor, invoice, location, selections or {}, kind, expenses or {},
                                st_by_ncm, difal_by_ncm, ncms or {})


def _lock_agro_invoice(actor, invoice_id):
    from .bling import connection_owner
    from django.core.exceptions import PermissionDenied
    require(actor, 'core.operate_purchases')
    if connection_owner(actor) != 2:
        raise PermissionDenied
    domain_lock()
    invoice = PurchaseInvoiceImport.objects.select_for_update().select_related(
        'connection__company').filter(pk=invoice_id, connection__company_id=2,
                                      connection__company__active=True).first()
    if not invoice or invoice.connection.company.cnpj != invoice.connection.issuer:
        raise PermissionDenied
    if invoice.buyer_check != PurchaseInvoiceImport.BuyerCheck.MATCH:
        raise ValidationError('Reconsulte a nota para identificar a Agro como compradora no XML.')
    return invoice


def _check_agro_source(invoice, revision, kind):
    if invoice.revision != revision or invoice.error or invoice.rejected or invoice.discrepancy:
        raise ValidationError('Nota alterada ou com pendências. Confira novamente.')
    source = invoice.source
    eligible(source, reviewed=True, acquisition_kind=kind)
    if kind == 'BONUS' and any(Decimal(row.get('discount', '0')) for row in source['items']):
        raise ValidationError('Confira o desconto da nota antes de registrar a bonificação.')
    document = source.get('supplier_document')
    seller = source.get('xml_supplier_cnpj') if invoice.access_key[6:20] == invoice.connection.issuer else invoice.access_key[6:20]
    if not document or seller != document or Company.objects.filter(cnpj=document).exists():
        raise ValidationError('Confira a contraparte. Notas do grupo exigem regularização interempresa.')
    return document


def _agro_product_matches(invoice, index, product, row):
    from .services import compatible_units
    if not product or not product.active or product.kind != 'SIMPLE' or not compatible_units(product.unit, row['unit']):
        return False
    link = invoice.review_overrides.get('agro_products', {}).get(str(index))
    if link is None:
        return product.sku == row['code']
    return link == {'id': product.pk, 'sku': product.sku, 'code': row['code']}


def _import_agro_invoice(actor, invoice, location, selections, kind, expenses,
                         st_by_ncm, difal_by_ncm, ncms):
    from .services import compatible_units
    from apps.purchases.models import Supplier
    source = invoice.source
    document = source['supplier_document']
    supplier = Supplier.objects.select_for_update().filter(active=True,document=document).first()
    if not supplier:
        raise ValidationError('Cadastre o fornecedor da nota antes de criar o rascunho.')
    rows = source['items']
    if expenses:
        require(actor, 'core.operate_expenses')
        if kind != 'NORMAL' or set(selections) & set(expenses):
            raise ValidationError('Escolha estoque ou despesa para cada item. Bonificações exigem estoque.')
    if (set(selections) | set(expenses)) - set(range(len(rows))):
        raise ValidationError('Confira as linhas da nota.')
    codes = {r['code'] for r in rows} | set(selections.values())
    catalog = {p.sku:p for p in Product.objects.select_for_update().filter(
        active=True, kind='SIMPLE', sku__in=codes).order_by('pk')}
    from apps.expenses.models import ChartOfAccount
    categories = {c.pk:c for c in ChartOfAccount.objects.filter(
        company_id=2, active=True, postable=True, nature__in=['OPERATING','FINANCIAL','UNCLASSIFIED'],
        pk__in=[v[0] for v in expenses.values()])}
    treatments = [{} for _ in rows]
    products = []
    links = {}
    for index, row in enumerate(rows):
        if index in expenses:
            category_id, competence = expenses[index]
            if category_id not in categories or not isinstance(competence, date):
                raise ValidationError('Confira a categoria e a competência da despesa na Agro.')
            treatments[index] = dict(mode='NONSTOCK', category=categories[category_id], expense_date=competence)
            products.append(None)
            continue
        product = catalog.get(row['code'])
        if index in selections:
            if product and compatible_units(product.unit, row['unit']):
                raise ValidationError('O SKU já corresponde a um produto. Reabra a nota.')
            product = catalog.get(selections[index])
            if product:
                links[str(index)] = {'id': product.pk, 'sku': product.sku, 'code': row['code']}
        if not product or not compatible_units(product.unit, row['unit']):
            raise ValidationError('Confira o SKU e a unidade de ' + row['name'] + '.')
        products.append(product)
    for index, treatment in enumerate(treatments):
        treatment['ncm'] = ncms.get(index, '')
    if links:
        invoice.review_overrides = {**invoice.review_overrides, 'agro_products': links}
        audit(actor, invoice, 'bling_agro_link_products', after={'links': links})
    return _build_draft(actor=actor,invoice=invoice,supplier=supplier,location=location,products=products,
        discount=Decimal(source.get('discount','0'))-sum(Decimal(r.get('discount','0')) for r in rows),
        freight=Decimal(source.get('freight','0')),other_costs=Decimal(source.get('other_costs','0')),
        st_by_ncm=st_by_ncm, difal_by_ncm=difal_by_ncm,
        treatments=treatments, acquisition_kind=kind, installments=[] if kind == 'BONUS' else [(date.fromisoformat(i['date']),Decimal(i['amount']),'') for i in source.get('installments',[])])


def _agro_line_matches(invoice, index, line, row, product):
    if line.quantity != Decimal(row['quantity']) or line.unit_cost != Decimal(row['price']):
        return False
    if line.moves_stock:
        return _agro_product_matches(invoice, index, product, row)
    return (line.product_id is None and line.movement_id is None and line.category_id is not None
            and line.expense_date is not None and line.name_snapshot == row['name']
            and line.allocated_total == 0 and line.company_id == 2)


@transaction.atomic
def confirm_agro_draft(*, actor, invoice_id, revision, purchase_revision):
    from apps.purchases.models import Purchase, Supplier
    from apps.finance.models import FinancialAccount

    require(actor, 'core.confirm_purchases')
    invoice = _lock_agro_invoice(actor, invoice_id)
    order = Purchase.objects.select_for_update().filter(
        pk=invoice.purchase_id, company_id=2, source='bling', acquisition_kind__in=('NORMAL', 'BONUS'),
        external_id=invoice.external_id).first()
    if not order or invoice.approved_source != invoice.source:
        raise ValidationError('Reabra a compra para conferir sua origem.')
    document = _check_agro_source(invoice, revision, order.acquisition_kind)
    if order.status in ('ORDERED', 'RECEIVED'):
        return order
    if order.status != 'DRAFT':
        raise ValidationError('Confira a situação do rascunho.')
    if order.acquisition_kind == 'BONUS':
        if order.total or order.installments.exists() or order.items.exclude(allocated_total=0).exists():
            raise ValidationError('Bonificação não admite parcelas ou custo de entrada.')
    elif order.total <= 0 or order.total != Decimal(invoice.approved_source['total']):
        raise ValidationError('Confira a situação e o total da nota.')
    if not Supplier.objects.select_for_update().filter(pk=order.supplier_id, document=document).exists():
        raise ValidationError('O fornecedor mudou após a importação.')
    if order.account_id and not FinancialAccount.objects.select_for_update().filter(
            pk=order.account_id, company_id=2, active=True).exists():
        raise ValidationError('A conta prevista está indisponível.')
    rows = invoice.approved_source['items']
    lines = list(order.items.select_related('product').order_by('pk'))
    if len(lines) != len(rows) or any(
            not _agro_line_matches(invoice, index, line, row, line.product)
            for index, (line, row) in enumerate(zip(lines, rows))):
        raise ValidationError('Confira os produtos, as unidades e os valores da nota.')
    from apps.expenses.services import category_path
    for line in lines:
        if not line.moves_stock:
            require(actor, 'core.operate_expenses')
            if category_path(line.category, company_id=2) != line.category_snapshot:
                raise ValidationError('A categoria da Agro mudou. Salve o rascunho novamente.')
    return purchases._confirm_locked(order, actor, purchase_revision)


@transaction.atomic
def receive_agro_purchase(*, actor, invoice_id, revision, purchase_revision, date):
    from apps.purchases.models import Purchase, Supplier

    require(actor, 'core.receive_purchases')
    invoice = _lock_agro_invoice(actor, invoice_id)
    order = Purchase.objects.select_for_update().filter(
        pk=invoice.purchase_id, company_id=2, source='bling', acquisition_kind__in=('NORMAL', 'BONUS'),
        external_id=invoice.external_id).first()
    if not order or invoice.approved_source != invoice.source:
        raise ValidationError('Confira a origem da compra antes de receber.')
    document = _check_agro_source(invoice, revision, order.acquisition_kind)
    if order.status == 'RECEIVED':
        if date != order.received_date:
            raise ValidationError('Compra já recebida em outra data.')
        return order
    if order.status != 'ORDERED' or order.revision != purchase_revision:
        raise ValidationError('Reabra a compra confirmada antes de receber.')
    if not Supplier.objects.select_for_update().filter(pk=order.supplier_id, document=document).exists():
        raise ValidationError('O fornecedor mudou após a confirmação.')
    lines = list(order.items.order_by('pk'))
    rows = invoice.approved_source['items']
    products = {p.pk: p for p in Product.objects.select_for_update().filter(
        pk__in=[i.product_id for i in lines]).order_by('pk')}
    if not lines or len(lines) != len(rows) or any(
            item.movement_id or not _agro_line_matches(invoice, index, item, row, products.get(item.product_id))
            for index, (item, row) in enumerate(zip(lines, rows))):
        raise ValidationError('Confira os produtos, as quantidades e as unidades da nota.')
    if not any(line.moves_stock for line in lines):
        raise ValidationError('Compra sem estoque. Não há mercadoria para receber.')
    return purchases._receive_locked(order, actor, date, purchase_revision)


@transaction.atomic
def edit_agro_draft(*, actor, invoice_id, revision, purchase_revision, location, account,
                    external_freight, notes, installments, st_by_ncm='', difal_by_ncm=''):
    from apps.purchases.models import Purchase, Supplier

    invoice = _lock_agro_invoice(actor, invoice_id)
    order = Purchase.objects.select_for_update().filter(
        company_id=2, pk=invoice.purchase_id, source='bling', external_id=invoice.external_id,
        acquisition_kind__in=('NORMAL', 'BONUS'), status='DRAFT').first()
    if not order or invoice.approved_source != invoice.source or order.revision != purchase_revision:
        raise ValidationError('O rascunho mudou. Recarregue a página antes de editar.')
    document = _check_agro_source(invoice, revision, order.acquisition_kind)
    if order.acquisition_kind == 'BONUS' and (account or external_freight or installments):
        raise ValidationError('Bonificação não admite conta, frete pago ou parcelas.')
    if not Supplier.objects.select_for_update().filter(pk=order.supplier_id, active=True, document=document).exists():
        raise ValidationError('O cadastro do fornecedor diverge da nota.')
    if not installments and order.total:
        raise ValidationError('Mantenha ao menos uma parcela para o total da nota.')
    # Read the fiscal fields only from the locked purchase, never the edit form.
    rows = invoice.approved_source['items']
    lines = list(order.items.select_for_update().order_by('pk'))
    if len(rows) != len(lines):
        raise ValidationError('As linhas da compra divergem da nota.')
    items = []
    for index, (line, row) in enumerate(zip(lines, rows)):
        if not _agro_line_matches(invoice, index, line, row, line.product):
            raise ValidationError('Confira o SKU e a unidade de ' + row['name'] + '.')
        item = {key: getattr(line, key) for key in (
            'product_id', 'quantity', 'unit_cost', 'discount', 'ncm', 'ipi', 'st', 'difal',
            'invoice_st', 'invoice_other_tax', 'recoverable_tax', 'credit_evidence', 'fiscal_components')}
        items.append(dict(item, original_line=line.pk, moves_stock=line.moves_stock,
                          name=line.name_snapshot, category_id=line.category_id, expense_date=line.expense_date))
    if external_freight and not any(line.moves_stock for line in lines):
        raise ValidationError('Frete externo de estoque exige ao menos uma mercadoria.')
    data = {field: getattr(order, field) for field in purchases.FIELDS}
    data.update(location=location, account=account, external_freight=external_freight, notes=notes)
    return purchases._save_draft(actor=actor, company_id=2, key=order.key, data=data, items=items,
                                 installments=installments, purchase_id=order.pk, revision=purchase_revision,
                                 st_by_ncm=st_by_ncm, difal_by_ncm=difal_by_ncm)


def _build_draft(*,actor,invoice,supplier,location,products,discount,freight,other_costs,installments,
                 acquisition_kind='NORMAL',treatments=None,external_freight=None,account=None,
                 st_by_ncm='',difal_by_ncm=''):
    company_id = invoice.connection.company_id
    source_rows = invoice.source['items']
    if len(products) != len(source_rows): raise ValidationError('Vincule todos os itens da nota.')
    treatments=treatments or [{} for _ in source_rows]
    if len(treatments)!=len(source_rows):raise ValidationError('Confira o tratamento de todos os itens.')
    fiscal=invoice.source.get('fiscal')
    if fiscal and (Decimal(fiscal['difference']) or fiscal['issues']):
        raise ValidationError('Composição fiscal não conciliada. '+purchases.reconciliation_message(Decimal(fiscal['vNF']),Decimal(fiscal['reconstructed']),'Total reconstruído do XML')+' '+' '.join(fiscal['issues']))
    items = []
    st_groups=parse_ncm_taxes(st_by_ncm,'ICMS-ST')
    difal_groups=parse_ncm_taxes(difal_by_ncm,'DIFAL')
    from apps.products.services import save_product
    for product, row, treatment in zip(products, source_rows,treatments):
        mode=treatment.get('mode','STOCK')
        if mode not in ('STOCK','NEW','NONSTOCK'):raise ValidationError('Tratamento do item inválido.')
        if mode=='NEW':
            product=save_product(actor=actor,data=dict(sku=treatment.get('new_sku',''),name=treatment.get('new_name',''),unit=treatment.get('new_unit','UN'),kind='SIMPLE',active=True))
        if mode!='NONSTOCK' and not product:raise ValidationError('Selecione ou cadastre o produto que entrará no estoque.')
        ncm=str(treatment.get('ncm') or row.get('ncm') or '').strip()
        if row.get('ncm') and ncm!=row['ncm']:
            raise ValidationError('NCM diverge do XML validado. Reconsulte o documento.')
        ipi=Decimal(treatment.get('ipi') if treatment.get('ipi') is not None else row.get('ipi',0))
        if 'ipi' in row and ipi!=Decimal(row['ipi']):
            raise ValidationError('IPI diverge do XML validado. Reconsulte o documento.')
        if 'invoice_st' in row and treatment.get('invoice_st') is not None and Decimal(treatment['invoice_st'])!=Decimal(row['invoice_st']):
            raise ValidationError('ST incluído diverge do XML validado.')
        quantity=Decimal(row['quantity'])
        price=Decimal(row['price'])
        item_discount=Decimal(treatment.get('discount') if treatment.get('discount') is not None else row.get('discount',0))
        if row.get('fiscal_components') and item_discount != Decimal(row['discount']):
            raise ValidationError('O desconto do item diverge do XML validado.')
        components = dict(row.get('fiscal_components', {}))
        if 'fiscal_price' in row:
            components.update({k: row[k] for k in ('fiscal_price', 'fiscal_gross', 'rounding_delta')})
        gross = Decimal(row['fiscal_gross']) if 'fiscal_gross' in row else (quantity*price).quantize(CENT, rounding=ROUND_HALF_UP)
        net_basis = gross - item_discount
        if net_basis < 0:
            raise ValidationError('Desconto do item não pode exceder o valor bruto da linha.')
        items.append(dict(product_id=product.pk if product else None,quantity=quantity,unit_cost=price,discount=item_discount,
            ncm=ncm,ipi=ipi,st=Decimal('0'),difal=Decimal('0'),net_basis=net_basis,
            invoice_st=Decimal(treatment.get('invoice_st') if treatment.get('invoice_st') is not None else row.get('invoice_st',0)),invoice_other_tax=Decimal(row.get('invoice_other_tax','0')),
            credit_evidence=treatment.get('credit_evidence', ''),
            recoverable_tax=Decimal(treatment.get('recoverable_tax') or 0),fiscal_components=components,
            expense_date=treatment.get('expense_date') if mode=='NONSTOCK' else None,
            moves_stock=mode!='NONSTOCK',name=row['name'],category_id=treatment.get('category').pk if treatment.get('category') else None))
    allocate_ncm_taxes(items,st_groups,'st')
    allocate_ncm_taxes(items,difal_groups,'difal')
    for item in items:
        item.pop('net_basis')
    purchase = purchases._save_draft(actor=actor, company_id=company_id, key=uuid4(), data=dict(supplier=supplier, location=location, account=account,
        document=invoice.number, series=invoice.series, date=invoice.issued_on, acquisition_kind=acquisition_kind,discount=discount,
        freight=freight, external_freight=external_freight or Decimal(0), other_costs=other_costs, notes='Importada do Bling; conferir parcelas e recebimento.'), items=items, installments=installments)
    # Bonus invoices retain a fiscal document but create no supplier obligation.
    # Normal purchases include IPI in the supplier NF, and exclude separately paid entry ST/DIFAL.
    fiscal_composition=purchase.products_total-purchase.item_discounts-discount+freight+other_costs+sum((i.ipi+i.invoice_st+i.invoice_other_tax for i in purchase.items.all()),Decimal(0))
    if fiscal_composition != Decimal(invoice.source['total']):
        raise ValidationError(purchases.reconciliation_message(Decimal(invoice.source['total']),fiscal_composition,'Total dos itens com descontos e custos'))
    purchase.source='bling';purchase.external_id=invoice.external_id;purchase.save(update_fields=['source','external_id'])
    invoice.purchase = purchase; invoice.approved_source = invoice.source; invoice.revision += 1
    invoice.save(update_fields=['purchase', 'approved_source', 'revision', 'review_overrides'])
    audit(actor, invoice, 'bling_purchase_draft', after={'purchase': purchase.pk, 'review_method': 'explicit_draft_import','acquisition_kind':acquisition_kind,'items':[{k:str(v) for k,v in i.items()} for i in items]})
    return purchase


@transaction.atomic
def set_rejected(*, actor, invoice_id, revision, rejected, company_id=1, reason=''):
    from .bling import connection_owner
    from django.core.exceptions import PermissionDenied
    if connection_owner(actor) != company_id:
        raise PermissionDenied
    if company_id == 2:
        from apps.sales.tax_access import require_agro_configuration
        require_agro_configuration(actor, 'core.operate_purchases')
        if not reason.strip() or len(reason) > 500:
            raise ValidationError('Informe o motivo da decisão.')
    else:
        _require_owner(1, actor)
    require(actor, 'core.operate_purchases')
    domain_lock()
    invoice = PurchaseInvoiceImport.objects.select_for_update().select_related('connection__company').filter(
        pk=invoice_id, connection__company_id=company_id).first()
    if not invoice or company_id == 2 and (not invoice.connection.company.active or
                                           invoice.connection.company.cnpj != invoice.connection.issuer):
        raise PermissionDenied
    if invoice.purchase_id:
        raise ValidationError('Esta nota já gerou uma compra. Use o cancelamento da compra.')
    if invoice.revision != revision:
        raise ValidationError('Nota mudou. Reabra a página antes de continuar.')
    if invoice.rejected != rejected:
        invoice.rejected = rejected
        invoice.revision += 1
        invoice.save(update_fields=['rejected', 'revision'])
        audit(actor, invoice, 'bling_purchase_reject' if rejected else 'bling_purchase_reopen',
              after={'rejected': rejected, 'company': company_id, 'reason': reason.strip()})
    return invoice


@transaction.atomic
def cancel_agro_purchase(*, actor, invoice_id, revision, purchase_revision, reason):
    from apps.purchases.models import Purchase
    require(actor, 'core.cancel_purchases')
    invoice = _lock_agro_invoice(actor, invoice_id)
    order = Purchase.objects.select_for_update().filter(
        pk=invoice.purchase_id, company_id=2, source='bling', acquisition_kind__in=('NORMAL', 'BONUS'),
        external_id=invoice.external_id).first()
    if not order or not invoice.approved_source:
        raise ValidationError('Confira o vínculo da compra com a NF-e da Agro.')
    if order.status == 'CANCELLED':
        return order
    if invoice.revision != revision or order.revision != purchase_revision:
        raise ValidationError('A nota ou a compra mudou. Reabra a conferência.')
    if order.status not in ('ORDERED', 'RECEIVED'):
        raise ValidationError('Somente compras confirmadas podem ser canceladas.')
    if order.items.filter(moves_stock=False).exists():
        require(actor, 'core.operate_expenses')
    return purchases._cancel_agro_locked(order, actor, reason)
