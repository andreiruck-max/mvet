"""Documentary intake of a supplier-issued NF-e in the Agro laboratory."""
from datetime import date
from decimal import Decimal
import re

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.accounts.company_access import has_company_permission
from apps.core.models import Company
from apps.core.services import audit
from apps.integrations.normalization import decimal_text, normalize
from apps.integrations.xml_discounts import LIMIT, NS, bounded_xml_root, buyer_evidence, extract_discounts
from apps.inventory.models import StockLocation
from apps.inventory.services import domain_lock
from apps.products.models import Product
from .models import GroupInvoiceDocument, GroupInvoiceProduct


def require_buyer(actor):
    scope = getattr(actor, '_mvet_company_scope', None)
    if not scope or scope.group or scope.company_ids != (2,) or not has_company_permission(actor, 2, 'core.operate_purchases'):
        raise PermissionDenied


def projection(raw, seller, buyer):
    root = bounded_xml_root(raw)
    documents = root.findall('n:NFe/n:infNFe', NS)
    protocols = root.findall('n:protNFe/n:infProt', NS)
    if root.tag != '{%s}nfeProc' % NS['n'] or len(documents) != 1 or len(protocols) != 1:
        raise ValidationError('Envie o XML processado de uma NF-e com seu protocolo.')
    info, protocol = documents[0], protocols[0]
    key = protocol.findtext('n:chNFe', '', NS)
    environment = info.findtext('n:ide/n:tpAmb', '', NS)
    authorization = protocol.findtext('n:nProt', '', NS)
    if (not re.fullmatch('[0-9]{44}', key) or info.get('Id') != 'NFe'+key or
            key[20:22] != '55' or info.findtext('n:ide/n:mod', '', NS) != '55' or
            environment not in ('1', '2') or protocol.findtext('n:tpAmb', '', NS) != environment or
            protocol.findtext('n:cStat', '', NS) not in ('100', '150') or not re.fullmatch('[0-9]{15}', authorization)):
        raise ValidationError('Chave, modelo, ambiente ou protocolo de autorização incompatível.')
    parties = buyer_evidence(info, key)
    if (not seller or not buyer or parties != {'issuer': seller, 'recipient': buyer,
            'direction': '1', 'other_recipient': False} or info.findtext('n:ide/n:finNFe', '', NS) != '1'):
        raise ValidationError('A nota deve ser de saída normal da Mercadovet com a Agro como destinatária.')
    rows = []
    for product in info.findall('n:det/n:prod', NS):
        rows.append({field: product.findtext('n:'+tag, '', NS) for field, tag in (
            ('codigo','cProd'), ('descricao','xProd'), ('unidade','uCom'), ('quantidade','qCom'),
            ('valor','vUnCom'), ('cfop','CFOP'))})
    payload = dict(chaveAcesso=key, numero=info.findtext('n:ide/n:nNF', '', NS),
                   serie=info.findtext('n:ide/n:serie', '', NS), dataEmissao=info.findtext('n:ide/n:dhEmi', '', NS),
                   valorNota=info.findtext('n:total/n:ICMSTot/n:vNF', '', NS), itens=rows, tipo='0')
    source = normalize(payload, seller, price_places=10)
    amounts = extract_discounts(info, payload, price_places=10)
    fiscal = amounts.get('fiscal', {})
    if (not fiscal or fiscal['issues'] or Decimal(fiscal['difference']) or 'line_numbers' not in amounts
            or any(not row['code'] or Decimal(row['quantity']) <= 0 for row in source['items'])):
        raise ValidationError('Confira os itens, a numeração das linhas e os totais fiscais da NF-e.')
    for row, pos, discount, taxes in zip(source['items'], amounts['line_numbers'], amounts['items'], amounts['tax_items']):
        row.update(position=pos, discount=discount, taxes=taxes)
    terms = []
    duplicates = info.findall('n:cobr/n:dup', NS)
    if len(duplicates) > 120:
        raise ValidationError('O XML excede o limite de 120 duplicatas por NF-e.')
    for term in duplicates:
        try:
            due = date.fromisoformat(term.findtext('n:dVenc', '', NS))
        except ValueError:
            raise ValidationError('Vencimento inválido no XML.') from None
        amount = decimal_text(term.findtext('n:vDup', '', NS), 2)
        if Decimal(amount) <= 0:
            raise ValidationError('Valor de duplicata inválido no XML.')
        terms.append(dict(number=term.findtext('n:nDup', '', NS), due=due.isoformat(), amount=amount))
    return dict(key=key, seller=seller, buyer=buyer, number=source['number'], series=source['series'],
                date=source['date'], total=source['total'], environment=environment, protocol=authorization,
                items=source['items'], fiscal=fiscal, installments=terms)


def match_products(document, actor):
    """Called inside the same domain lock as intake or explicit reconciliation."""
    linked = set(document.product_links.values_list('position', flat=True))
    pending = [item for item in document.evidence['items'] if item['position'] not in linked]
    codes = {item['code'] for item in pending}
    products = {p.sku: p for p in Product.objects.select_for_update().filter(
        sku__in=codes, active=True, kind='SIMPLE').order_by('pk')}
    links = []
    for item in pending:
        product = products.get(item['code'])
        if product and item['unit'] and item['unit'] == product.unit.strip().upper():
            links.append(GroupInvoiceProduct(document=document, position=item['position'], product=product,
                                             name_snapshot=product.name, actor=actor))
    if links:
        GroupInvoiceProduct.objects.bulk_create(links)
        audit(actor, document, 'match_group_invoice_products',
              after={'lines': [link.position for link in links]})
    return len(links)


@transaction.atomic
def reconcile_document(actor, document_id):
    domain_lock()
    require_buyer(actor)
    document = get_object_or_404(GroupInvoiceDocument, pk=document_id, buyer_id=2, supplier_id=1)
    return match_products(document, actor)


@login_required
@require_http_methods(['POST'])
def reconcile(request, pk):
    count = reconcile_document(request.user, pk)
    if count:
        messages.success(request, f'Linhas vinculadas ao cadastro: {count}.')
    else:
        messages.info(request, 'Nenhum vínculo novo. Confira o SKU, a unidade e a situação do produto no cadastro.')
    return redirect('agro_invoice_intake')


@transaction.atomic
def receive_document(actor, raw):
    domain_lock()
    require_buyer(actor)
    companies = dict(Company.objects.filter(active=True, pk__in=(1, 2)).values_list('pk', 'cnpj'))
    evidence = projection(raw, companies.get(1), companies.get(2))
    document, created = GroupInvoiceDocument.objects.get_or_create(access_key=evidence['key'],
        defaults={'buyer_id': 2, 'supplier_id': 1, 'evidence': evidence, 'actor': actor})
    if document.evidence != evidence:
        raise ValidationError('Esta chave já foi importada com dados diferentes. Confira o XML original.')
    if created:
        match_products(document, actor)
        audit(actor, document, 'receive_group_invoice', after={'buyer': 2, 'supplier': 1, 'key': document.access_key})
    return created


def installment_review(evidence):
    from .services import reconciliation_message

    terms = evidence['installments']
    if not terms:
        return ['O XML não informa duplicatas.']
    issues = []
    total = sum(Decimal(term['amount']) for term in terms)
    invoice_total = Decimal(evidence['total'])
    if total != invoice_total:
        issues.append(reconciliation_message(invoice_total, total, 'Total das duplicatas'))
    seen = set()
    for index, term in enumerate(terms, 1):
        number = term['number'].strip()
        if number and number in seen:
            issues.append(f'Duplicata {index}: número {number} repetido no XML.')
        seen.add(number)
        if term['due'] < evidence['date']:
            issues.append(f'Duplicata {index}: vencimento anterior à emissão da NF.')
    return issues


class UploadForm(forms.Form):
    xml = forms.FileField(label='XML processado da NF-e')


@login_required
@require_http_methods(['GET', 'POST'])
def intake(request):
    require_buyer(request.user)
    form = UploadForm(request.POST if request.method == 'POST' else None, request.FILES if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        try:
            created = receive_document(request.user, form.cleaned_data['xml'].read(LIMIT+1))
        except ValidationError as exc:
            form.add_error('xml', exc)
        else:
            messages.success(request, 'NF-e recebida para conferência.' if created else 'Esta NF-e já foi recebida.')
            return redirect('agro_invoice_intake')
    rows = GroupInvoiceDocument.objects.filter(buyer_id=2, supplier_id=1).order_by('-pk')
    page = Paginator(rows.select_related('transfer__location','transfer__incoming__reversal').prefetch_related('product_links', 'transfer__payables', 'transfer__coverages__consumption__item__sale', 'transfer__coverages__consumption__movement__product'), 20).get_page(request.GET.get('page'))
    for document in page:
        document.installment_issues = installment_review(document.evidence)
        links = {link.position: link for link in document.product_links.all()}
        document.product_rows = [(item, links.get(item['position'])) for item in document.evidence['items']]
        document.pending_products = len(document.product_rows) - len(links)
    return render(request, 'purchases/agro_invoices.html', {'form': form, 'page': page, 'locations': StockLocation.objects.filter(active=True) if request.user.is_superuser else ()})
