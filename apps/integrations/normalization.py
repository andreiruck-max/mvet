"""Strict, allowlisted projection of the official NF-e detail contract."""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from django.core.exceptions import ValidationError


def decimal_text(value, places=6):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0 or number >= Decimal('1000000000000'):
            raise ValueError
        if number != number.quantize(Decimal(1).scaleb(-places)):
            raise ValueError
        return format(number.quantize(Decimal(1).scaleb(-places)), 'f')
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError('Valor externo inválido ou com precisão excessiva.')


def text(value, maximum):
    value = str(value if value is not None else '').strip()
    if len(value) > maximum:
        raise ValidationError('Campo externo excede o limite aceito.')
    return value


def monetary_field(value, field):
    try:
        return decimal_text(value, 2)
    except ValidationError as exc:
        raise ValidationError(f'Campo {field}: {exc.messages[0]}') from None


def purchase_values(item, position):
    sku = text(item.get('codigo'), 120) or 'sem SKU'
    field = 'quantidade'
    try:
        quantity = decimal_text(item.get(field), 4)
        field = 'valor'
        original = Decimal(decimal_text(item.get(field), 10))
        price = original.quantize(Decimal('.000001'), rounding=ROUND_HALF_UP)
        values = {'quantity': quantity, 'price': decimal_text(price)}
        if original != price:
            with localcontext() as context:
                context.prec = 40
                gross = (Decimal(quantity) * original).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                rounded = (Decimal(quantity) * price).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
            values.update(fiscal_price=str(original), fiscal_gross=str(gross), rounding_delta=str(gross-rounded))
        return values
    except ValidationError as exc:
        raise ValidationError(f'Item {position}, SKU {sku}, campo {field}: {exc.messages[0]}') from None


def normalize(payload, issuer):
    if not isinstance(payload, dict):
        raise ValidationError('Resposta de nota inválida.')
    key = text(payload.get('chaveAcesso'), 44)
    if len(key) != 44 or not key.isascii() or not key.isdecimal() or key[6:20] != issuer:
        raise ValidationError('Chave ausente, inválida ou de outro emitente. Confira a conexão.')
    number = text(payload.get('numero'), 30)
    series = text(payload.get('serie'), 10)
    if not number.isdecimal() or not series.isdecimal():
        raise ValidationError('Número ou série inválidos.')
    if str(int(key[25:34])) != str(int(number)) or str(int(key[22:25])) != str(int(series)):
        raise ValidationError('Número ou série não correspondem à chave fiscal.')
    try:
        issued = date.fromisoformat(str(payload['dataEmissao'])[:10])
    except (KeyError, ValueError):
        raise ValidationError('Data de emissão inválida.')
    items = payload.get('itens')
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ValidationError('Nota precisa conter de 1 a 100 itens.')
    rows = []
    for item in items:
        if not isinstance(item, dict):
            raise ValidationError('Item inválido.')
        rows.append({
            'code': text(item.get('codigo'), 120), 'name': text(item.get('descricao'), 240),
            'unit': text(item.get('unidade'), 12).upper(),
            **(purchase_values(item, len(rows)+1) if str(payload.get('tipo')) == '0' else {
                'quantity': decimal_text(item.get('quantidade'), 4),
                'price': decimal_text(item.get('valor')),
            }),
            'type': text(item.get('tipo'), 1), 'cfop': text(item.get('cfop'), 4),
        })
    discounts = payload.get('_xml_discounts')
    if discounts:
        for row, discount in zip(rows, discounts['items']):
            row['discount'] = monetary_field(discount, f"desconto do SKU {row['code'] or 'sem SKU'}")
        # Read-only, validated XML enrichment; never infer tax from gross/net differences.
        for row, tax in zip(rows, discounts.get('tax_items', []) if str(payload.get('tipo'))=='0' else []):
            row['ncm'] = text(tax.get('ncm', ''), 8)
            row['ipi'] = monetary_field(tax.get('ipi', '0'), f"IPI do SKU {row['code'] or 'sem SKU'}")
    store = payload.get('loja') or {}
    if not isinstance(store, dict): raise ValidationError('Loja externa inválida.')
    contact = payload.get('contato') or {}
    if not isinstance(contact, dict): raise ValidationError('Contato externo inválido.')
    installments = []
    if str(payload.get('tipo')) == '1':
        parcels = payload.get('parcelas') or []
        if not isinstance(parcels, list) or len(parcels) > 60:
            raise ValidationError('Nota de venda excede o limite de 60 parcelas.')
        for parcel in parcels:
            try:
                due = date.fromisoformat(str(parcel['data'])[:10])
                amount = decimal_text(parcel['valor'], 2)
            except (KeyError, TypeError, ValueError):
                raise ValidationError('Parcela do Bling sem vencimento ou valor válido.')
            if due < issued or Decimal(amount) <= 0:
                raise ValidationError('Parcela do Bling com vencimento anterior à venda ou valor não positivo.')
            installments.append({'due_date': due.isoformat(), 'amount': amount})
    return {**({'commission_installments': installments} if installments else {}), **({'discount': monetary_field(discounts['total'], 'desconto total')} if discounts else {}), 'number': str(int(number)), 'series': str(int(series)), 'key': key,
            'customer_name': text(contact.get('nome'), 240),
            'date': issued.isoformat(), 'status': text(payload.get('situacao'), 20),
            'type': text(payload.get('tipo'), 1), 'purpose': text(payload.get('finalidade'), 1),
            'store': text(store.get('id'), 40),
            'order': text(payload.get('numeroPedidoLoja'), 120),
            'total': monetary_field(payload.get('valorNota'), 'valorNota'),
            'freight': monetary_field(payload.get('valorFrete', 0), 'valorFrete'), 'items': rows}


def eligibility(source, *, purpose_reviewed=False):
    if source['status'] not in ('5', '6') or source['type'] != '1':
        raise ValidationError('Somente NF autorizada ou com DANFE emitida, de saída, pode gerar venda.')
    purpose = source.get('purpose', '')
    if purpose not in ('', '1'):
        raise ValidationError('Finalidade externa diferente de normal. Nota bloqueada.')
    if not purpose and purpose_reviewed is not True:
        raise ValidationError('O Bling não informou a finalidade. Confira o documento e confirme explicitamente que é uma venda de finalidade normal.')
    for row in source['items']:
        # Fail closed. Nature/CFOP still requires the operator's explicit review.
        cfop = row['cfop']
        if row['type'] != 'P' or len(cfop) != 4 or cfop[0] not in '567' or cfop[1] != '1':
            raise ValidationError('Item não identificado como venda de mercadoria. Confira CFOP/natureza; remessas e transferências não são vendas.')
        if not row['code'] or Decimal(row['quantity']) <= 0:
            raise ValidationError('Item sem código ou quantidade válida.')
