from datetime import date
from decimal import Decimal
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from apps.core.services import audit, require
from apps.inventory.services import domain_lock, _fingerprint, _require_owner
from apps.products.models import Product
from apps.sales import services as sales
from .models import InvoiceImport, ProductAlias
from .normalization import normalize, eligibility, text


@transaction.atomic
def stage(*, actor, connection, payload):
    from .bling import require_connection_owner
    require_connection_owner(actor, connection)
    require(actor, 'core.fetch_bling')
    domain_lock()
    if not isinstance(payload, dict): raise ValidationError('Detalhe externo inválido.')
    external_id = text(payload.get('id'), 40)
    if not external_id.isascii() or not external_id.isdecimal():
        raise ValidationError('Identificador externo inválido.')
    obj = InvoiceImport.objects.select_for_update().filter(connection=connection, external_id=external_id).first()
    try:
        source = normalize(payload, connection.issuer)
    except ValidationError as exc:
        # Preserve previous trusted fields, but block unconfirmed approval.
        if obj is None:
            obj = InvoiceImport(connection=connection, external_id=external_id, number='', fingerprint='')
        obj.error = '; '.join(exc.messages)[:500]
        obj.discrepancy = bool(obj.sale_id)
        if obj.status != 'IGNORED' and not obj.sale_id: obj.status = 'ERROR'
        obj.revision += 1; obj.save()
        audit(actor, obj, 'bling_invalid_detail', after={'error': obj.error})
        return obj
    other = InvoiceImport.objects.filter(access_key=source['key']).exclude(pk=obj.pk if obj else None).first()
    if other:
        raise ValidationError('Chave fiscal já vinculada a outra entrada. Conferir duplicidade.')
    if obj and obj.access_key and obj.access_key != source['key']:
        obj.error = 'O identificador externo retornou outra chave fiscal. Conferência bloqueada.'
        obj.discrepancy = True; obj.revision += 1
        if not obj.sale_id and obj.status != 'IGNORED': obj.status = 'ERROR'
        obj.save()
        audit(actor, obj, 'bling_identity_conflict', after={'error': obj.error})
        return obj
    # Display-only customer names do not invalidate a commercial review or flag
    # old imports when the field is fetched for the first time.
    def commercial(value):
        result = {k: v for k, v in value.items() if k != 'customer_name'}
        if not result.get('commission_installments'): result.pop('commission_installments', None)
        # Printing changes the external status, not the commercial document.
        if result.get('status') == '6': result['status'] = '5'
        return result
    fingerprint = _fingerprint(commercial(source))
    if obj is None:
        obj = InvoiceImport(connection=connection, external_id=external_id)
    changed = bool(obj.pk and commercial(obj.source) != commercial(source))
    obj.source = source; obj.fingerprint = fingerprint
    obj.access_key = source['key']; obj.number = source['number']; obj.series = source['series']
    obj.issued_on = date.fromisoformat(source['date']); obj.source_status = source['status']
    obj.error = ''
    # Missing purpose may enter the review queue, never an automatic sale.
    try: eligibility(source, purpose_reviewed=True)
    except ValidationError as exc: obj.error = '; '.join(exc.messages)[:500]
    if obj.sale_id:
        obj.discrepancy = obj.discrepancy or changed
    elif obj.status != 'IGNORED':
        obj.status = 'ERROR' if obj.error else 'PENDING'
    if changed: obj.revision += 1
    obj.save()
    audit(actor, obj, 'bling_stage', after={'fingerprint': fingerprint, 'status': obj.status, 'changed': changed})
    return obj


def compatible_units(local, external):
    """Only spelling aliases; never convert quantities or packaging."""
    local, external = local.strip().upper(), external.strip().upper()
    return bool(local and external) and (local == external or {local, external} <= {'UN', 'UNID'})


def resolve(connection, row):
    aliases = ProductAlias.objects.filter(connection=connection, code=row['code'])
    alias = aliases.select_related('product').filter(unit='').first()
    if alias:
        product = alias.product
    else:
        ids = list(aliases.values_list('product_id', flat=True).distinct())
        if len(ids) > 1:
            return None  # Legacy conflicting mappings need an explicit new choice.
        product = Product.objects.filter(pk=ids[0]).first() if ids else Product.objects.filter(sku=row['code']).first()
    if not product or not product.active:
        return None
    return product


def _lock_sale_review(actor, invoice_id, company_id):
    from django.core.exceptions import PermissionDenied
    from .bling import connection_owner
    if connection_owner(actor) != company_id:
        raise PermissionDenied
    invoice = InvoiceImport.objects.select_for_update().select_related('connection__company').filter(
        pk=invoice_id, connection__company_id=company_id).first()
    if not invoice or (company_id == 2 and (not invoice.connection.company.active or
                                           invoice.connection.company.cnpj != invoice.connection.issuer)):
        raise PermissionDenied
    return invoice


@transaction.atomic
def map_product(*, actor, invoice_id, revision, code, product, unit=None, company_id=1):
    require(actor, 'core.review_bling'); require(actor, 'core.map_bling_products')
    domain_lock()
    invoice = _lock_sale_review(actor, invoice_id, company_id)
    if company_id == 2 and (invoice.status != 'PENDING' or invoice.error or invoice.discrepancy):
        raise ValidationError('Vincule produtos apenas em notas pendentes sem divergência.')
    if invoice.revision != revision or invoice.sale_id:
        raise ValidationError('Nota alterada ou já importada. Reabra a conferência.')
    code = code.strip()
    if not any(r['code'] == code for r in invoice.source.get('items', [])):
        raise ValidationError('Código não pertence à nota.')
    product = Product.objects.select_for_update().get(pk=product.pk)
    if company_id == 2 and any(not compatible_units(product.unit, row['unit'])
                               for row in invoice.source['items'] if row['code'] == code):
        raise ValidationError('Unidade divergente. Confira todas as linhas desse código antes de vincular.')
    if not code or not product.active:
        raise ValidationError('Selecione um produto ativo.')
    alias = ProductAlias.objects.filter(connection=invoice.connection, code=code, unit='').first()
    if alias and alias.product_id != product.pk:
        raise ValidationError('Código já possui outro vínculo. Revisão do cadastro exige tratamento separado.')
    exact = Product.objects.filter(sku=code).first()
    if exact and exact.pk != product.pk:
        raise ValidationError('Código coincide com outro SKU do MVet. Corrija o cadastro antes de vincular.')
    alias, _ = ProductAlias.objects.get_or_create(connection=invoice.connection, code=code, unit='', defaults={'product': product})
    invoice.revision += 1; invoice.save(update_fields=['revision'])
    audit(actor, alias, 'bling_map_product', after={'code': code, 'local_unit': product.unit, 'product': product.pk, 'scope': 'external_code', 'connection': invoice.connection_id, 'invoice': invoice.pk})


@transaction.atomic
def approve(*, actor, invoice_id, revision, data, extra_costs, reviewed, purpose_reviewed=False):
    require(actor, 'core.review_bling'); require(actor, 'core.approve_bling')
    require(actor, 'core.operate_sales'); require(actor, 'core.confirm_sales')
    domain_lock()
    invoice = InvoiceImport.objects.select_for_update().get(pk=invoice_id, connection__company_id=_require_owner(1, actor))
    if invoice.sale_id: return invoice.sale
    if invoice.revision != revision or invoice.status != 'PENDING' or reviewed is not True:
        raise ValidationError('Revise a nota atual e confirme os valores, inclusive os zeros.')
    eligibility(invoice.source, purpose_reviewed=reviewed)
    items = []
    for row in invoice.source['items']:
        product = resolve(invoice.connection, row)
        if product is None: raise ValidationError('Há produto sem vínculo válido. Relacione o código a um produto ativo.')
        items.append((product.pk, Decimal(row['quantity'])))
    # Never trust posted invoice identifiers, quantities or external costs.
    data = dict(data, customer_name=invoice.source.get('customer_name',''), date=invoice.issued_on, invoice_number=invoice.number, invoice_series=invoice.series)
    sale = sales.save_draft(actor=actor, key=uuid4(), data=data, items=items, extra_costs=extra_costs, commission_installments=invoice.source.get('commission_installments', []))
    sale.source = 'bling'; sale.external_id = invoice.external_id
    sale.save(update_fields=['source', 'external_id'])
    sale = sales.confirm(actor=actor, sale_id=sale.pk, revision=sale.revision)
    invoice.sale = sale; invoice.approved_source = invoice.source
    invoice.status = 'IMPORTED'; invoice.revision += 1
    invoice.save(update_fields=['sale', 'approved_source', 'status', 'revision'])
    audit(actor, invoice, 'bling_approve', after={'sale': sale.pk, 'fingerprint': invoice.fingerprint,
        'purpose_missing': not bool(invoice.source.get('purpose')),
        'purpose_reviewed': reviewed, 'review_action': 'confirm_sale'})
    return sale


@transaction.atomic
def set_ignored(*, actor, invoice_id, revision, ignored, reason, company_id=1):
    require(actor, 'core.review_bling'); require(actor, 'core.approve_bling')
    domain_lock()
    obj = _lock_sale_review(actor, invoice_id, company_id)
    if company_id == 2 and (ignored == (obj.status == 'IGNORED') or len(reason) > 500):
        raise ValidationError('Confira a situação da nota e informe o motivo em até 500 caracteres.')
    if obj.sale_id or obj.revision != revision or not reason.strip():
        raise ValidationError('Informe motivo e reabra a nota; importadas não podem ser ignoradas/reabertas.')
    old = obj.status
    obj.status = 'IGNORED' if ignored else ('ERROR' if obj.error else 'PENDING')
    obj.revision += 1; obj.save(update_fields=['status', 'revision'])
    audit(actor, obj, 'bling_ignore' if ignored else 'bling_reopen', {'status': old}, {'status': obj.status, 'reason': reason[:500]})


def review_routing(invoice):
    from .models import ReviewDefaults
    owner = invoice.connection.company_id
    defaults = ReviewDefaults.objects.select_related(
        'full_channel', 'full_location', 'default_channel', 'default_location').filter(pk=owner).first()
    if not defaults:
        return {}
    prefix = 'full' if invoice.source.get('store') == defaults.full_store else 'default'
    channel = getattr(defaults, prefix + '_channel')
    location = getattr(defaults, prefix + '_location')
    return {'channel': channel.pk if channel.active and channel.company_id == owner else None,
            'location': location.pk if location.active else None}


@transaction.atomic
def save_review_defaults(*, actor, data):
    from apps.accounts.access import master
    from .models import ReviewDefaults
    from .bling import connection_owner
    master(actor)
    company_id = connection_owner(actor)
    if company_id == 2:
        from apps.sales.tax_access import require_agro_configuration
        require_agro_configuration(actor, 'core.review_bling')
    domain_lock()
    obj = ReviewDefaults.objects.select_for_update().filter(pk=company_id).first() or ReviewDefaults(pk=company_id)
    fields = ['full_store', 'full_channel', 'full_location', 'default_channel', 'default_location']
    before = {f: str(getattr(obj, f + '_id' if f != 'full_store' else f)) for f in fields}
    for name in fields:
        value = data[name]
        if name != 'full_store':
            value.refresh_from_db()
            if not value.active: raise ValidationError('Canal ou estoque inativo. Reabra a configuração.')
            if name in ('full_channel', 'default_channel') and value.company_id != company_id:
                raise ValidationError('Canal de outra empresa. Reabra a configuração.')
        setattr(obj, name, value)
    obj.full_clean(); obj.save()
    audit(actor, obj, 'bling_review_defaults', before, {f: str(getattr(obj, f + '_id' if f != 'full_store' else f)) for f in fields})
    return obj
