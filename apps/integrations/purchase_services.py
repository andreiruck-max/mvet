"""Assisted incoming NF-e import: stage first, create an editable draft only."""
from datetime import date
from decimal import Decimal
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.db import transaction
from apps.core.services import require, audit
from apps.inventory.services import domain_lock, _fingerprint, _require_owner
from apps.purchases import services as purchases
from apps.products.models import Product
from .models import PurchaseInvoiceImport
from .normalization import normalize, text, decimal_text


def normalize_purchase(payload, issuer):
    if not isinstance(payload, dict): raise ValidationError('Nota de entrada inválida.')
    key = text(payload.get('chaveAcesso'), 44)
    # Incoming third-party NF-e has the supplier's CNPJ in its access key.
    source = normalize(payload, key[6:20])
    source.pop('customer_name', None)  # Purchases retain their existing supplier projection.
    if source['type'] != '0': raise ValidationError('Somente notas de entrada podem gerar compras.')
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
    for parcel in parcels:
        try:
            due = date.fromisoformat(str(parcel['data'])[:10])
            amount = decimal_text(parcel['valor'], 2)
        except (KeyError, TypeError, ValueError): raise ValidationError('Parcela externa inválida.')
        source['installments'].append({'date': due.isoformat(), 'amount': amount})
    return source


def eligible(source, *, reviewed=False, acquisition_kind='NORMAL'):
    if source['type'] != '0' or source['status'] not in ('5', '7'):
        raise ValidationError('A compra exige nota de entrada autorizada ou registrada no Bling.')
    if source['purpose'] not in ('', '1'):
        raise ValidationError('Nota complementar, ajuste ou devolução não pode gerar nova compra.')
    if reviewed is not True:
        raise ValidationError('Confira destinatário, finalidade de compra e produtos no documento.')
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
    _require_owner(connection.company_id, actor)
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
        try: eligible(source, reviewed=True)
        except ValidationError as exc: obj.error = '; '.join(exc.messages)[:500]
    obj.save()
    audit(actor, obj, 'bling_stage_purchase', after={'changed': changed, 'error': obj.error, 'buyer_check': status})
    return obj


@transaction.atomic
def create_draft(*, actor, invoice_id, revision, supplier, location, products, discount, freight, other_costs, installments, reviewed, acquisition_kind='NORMAL', treatments=None, supplier_data=None, external_freight=None, account=None):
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
    if invoice.source['supplier_document'] and supplier.document != invoice.source['supplier_document']:
        raise ValidationError('CPF/CNPJ do fornecedor selecionado não corresponde à nota. Corrija o cadastro.')
    source_rows = invoice.source['items']
    if len(products) != len(source_rows): raise ValidationError('Vincule todos os itens da nota.')
    treatments=treatments or [{} for _ in source_rows]
    if len(treatments)!=len(source_rows):raise ValidationError('Confira o tratamento de todos os itens.')
    items = []
    from apps.products.services import save_product
    for product, row, treatment in zip(products, source_rows,treatments):
        mode=treatment.get('mode','STOCK')
        if mode not in ('STOCK','NEW','NONSTOCK'):raise ValidationError('Tratamento do item inválido.')
        if mode=='NEW':
            product=save_product(actor=actor,data=dict(sku=treatment.get('new_sku',''),name=treatment.get('new_name',''),unit=treatment.get('new_unit','UN'),kind='SIMPLE',active=True))
        if mode!='NONSTOCK' and not product:raise ValidationError('Selecione ou cadastre o produto que entrará no estoque.')
        items.append(dict(product_id=product.pk if product else None,quantity=Decimal(row['quantity']),unit_cost=Decimal(row['price']),discount=treatment.get('discount',Decimal('0')),
            moves_stock=mode!='NONSTOCK',name=row['name'],category_id=treatment.get('category').pk if treatment.get('category') else None))
    purchase = purchases.save_draft(actor=actor, company_id=company_id, key=uuid4(), data=dict(supplier=supplier, location=location, account=account,
        document=invoice.number, series=invoice.series, date=invoice.issued_on, acquisition_kind=acquisition_kind,discount=discount,
        freight=freight, external_freight=external_freight or Decimal(0), other_costs=other_costs, notes='Importada do Bling; conferir parcelas e recebimento.'), items=items, installments=installments)
    # Financial composition must reconcile; no hidden inference for discount/tax.
    fiscal_composition=purchase.products_total-purchase.item_discounts-discount+freight+other_costs
    if fiscal_composition != Decimal(invoice.source['total']):
        raise ValidationError(purchases.reconciliation_message(Decimal(invoice.source['total']),fiscal_composition,'Total dos itens com descontos e custos'))
    purchase.source='bling';purchase.external_id=invoice.external_id;purchase.save(update_fields=['source','external_id'])
    invoice.purchase = purchase; invoice.approved_source = invoice.source; invoice.revision += 1; invoice.save()
    audit(actor, invoice, 'bling_purchase_draft', after={'purchase': purchase.pk, 'reviewed': True,'acquisition_kind':acquisition_kind,'items':[{k:str(v) for k,v in i.items()} for i in items]})
    return purchase


@transaction.atomic
def set_rejected(*, actor, invoice_id, revision, rejected):
    company_id = _require_owner(1, actor)
    require(actor, 'core.operate_purchases'); domain_lock()
    invoice = PurchaseInvoiceImport.objects.select_for_update().get(pk=invoice_id,connection__company_id=company_id)
    if invoice.purchase_id:
        raise ValidationError('Esta nota já gerou uma compra. Use o cancelamento da compra.')
    if invoice.revision != revision:
        raise ValidationError('Nota mudou. Reabra a página antes de continuar.')
    if invoice.rejected != rejected:
        invoice.rejected = rejected
        invoice.revision += 1
        invoice.save(update_fields=['rejected', 'revision'])
        audit(actor, invoice, 'bling_purchase_reject' if rejected else 'bling_purchase_reopen',
              after={'rejected': rejected})
    return invoice
