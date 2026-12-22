from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.access import master
from apps.inventory.models import StockLocation, StockOperation
from apps.inventory.services import _apply, _value_out, domain_lock, _fingerprint
from apps.products.models import Product
from . import agro_coverage
from .agro_invoices import installment_review, require_buyer
from .models import GroupInvoiceDocument, GroupInvoiceTransfer


class CoverageReview(ValidationError):
    def __init__(self, context):
        self.context = context
        super().__init__('Confira as vendas e a diferença de custo antes de transferir.')


@transaction.atomic
def transfer(actor, document_id, location_id=None, *, reverse=False, reason='', approval=''):
    master(actor)
    domain_lock()
    require_buyer(actor)
    doc = get_object_or_404(GroupInvoiceDocument.objects.select_related('buyer','supplier'),
                            pk=document_id, buyer_id=2, supplier_id=1)
    prior = GroupInvoiceTransfer.objects.filter(document=doc).select_related('incoming','outgoing','location').first()
    today = timezone.localdate()
    if reverse:
        if not prior or not reason.strip() or len(reason) > 180:
            raise ValidationError('Informe uma transferência e o motivo do estorno.')
        if hasattr(prior.incoming, 'reversal'):
            return prior
        if prior.payables.filter(settled__gt=0).exists():
            raise ValidationError('Estorne os pagamentos vinculados antes de estornar a transferência.')
        for op in (prior.incoming, prior.outgoing):
            reversal = StockOperation.objects.create(company_id=op.company_id, kind='REVERSAL', actor=actor,
                date=today, reason=reason.strip(), fingerprint=doc.access_key, reversal_of=op)
            for move in op.movements.order_by('product_id'):
                product = Product.objects.select_for_update().get(pk=move.product_id)
                if product.movements.filter(pk__gt=move.pk, operation__reversal__isnull=True,
                        operation__reversal_of__isnull=True).exclude(operation__in=[prior.incoming, prior.outgoing]).exists():
                    raise ValidationError(f'{product.sku}: há movimento posterior à transferência.')
                _apply(reversal, product, prior.location, -move.quantity, -(move.value + move.cost_variance),
                       variance_override=-move.cost_variance,
                       local_average_override=move.before_local_average, average_override=move.before_average,
                       unit_cost=move.unit_cost)
        agro_coverage.undo_coverage(actor, prior, reason.strip())
        return prior
    if prior:
        if str(prior.location_id) != str(location_id) or hasattr(prior.incoming, 'reversal'):
            raise ValidationError('Esta NF já possui uma transferência registrada. Confira o histórico.')
        return prior
    if not str(location_id).isascii() or not str(location_id).isdigit() or len(str(location_id)) > 18:
        raise ValidationError('Selecione o depósito físico.')
    if (not doc.supplier.active or doc.supplier.cnpj != doc.evidence['seller']
            or doc.buyer.cnpj != doc.evidence['buyer']):
        raise ValidationError('Os CNPJs da nota não correspondem às empresas ativas.')
    location = get_object_or_404(StockLocation, pk=location_id, active=True)
    if today < max(date.fromisoformat(doc.evidence['date']), doc.buyer.cutover_date, doc.supplier.cutover_date):
        raise ValidationError('A nota ou o corte da empresa está no futuro.')
    links = dict(doc.product_links.values_list('position','product_id'))
    amounts = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for row in doc.evidence['items']:
        if row['position'] not in links:
            raise ValidationError('Vincule todos os produtos antes da transferência.')
        taxes = row['taxes']
        value = sum(Decimal(taxes[k]) for k in ('gross','freight','insurance','other','ipi','invoice_st','invoice_other_tax')) - Decimal(row['discount'])
        if value < 0:
            raise ValidationError('Valor fiscal da linha negativo.')
        amount = amounts[links[row['position']]]
        amount[0] += Decimal(row['quantity'])
        amount[1] += value
    if sum(v for q,v in amounts.values()) != Decimal(doc.evidence['total']):
        raise ValidationError('Os valores das linhas divergem do total da NF.')
    rows, lines = [], []
    for product in Product.objects.select_for_update().filter(pk__in=amounts).order_by('pk'):
        if not product.active or product.movements.filter(operation__date__gt=today).exists():
            raise ValidationError(f'{product.sku}: produto inativo ou com movimento futuro.')
        quantity, value = amounts[product.pk]
        cost = _value_out(product, quantity, location, company_id=1)
        coverage = agro_coverage.plan(product, location, quantity, value)
        rows.extend(coverage)
        lines.append((product, quantity, value, cost, sum(row['delta'] for row in coverage)))
    if rows or approval:
        state = [actor.pk, doc.pk, location.pk, today, rows,
                 [(p.pk, qty, value, cost, p.movements.order_by('-pk').values_list('pk', flat=True).first())
                  for p, qty, value, cost, delta in lines]]
        token = signing.Signer(salt='agro-coverage').sign(_fingerprint(state))
        if not rows:
            raise ValidationError('Saldo alterado. Reabra a nota antes de transferir.')
        if approval != token:
            raise CoverageReview(dict(document=doc, location=location, rows=rows, lines=lines,
                                      approval=token, changed=bool(approval),
                                      total_delta=sum(row['delta'] for row in rows)))
    operations = [StockOperation.objects.create(company_id=company, kind=kind, actor=actor,
        date=today, reason=f'NF de fornecimento {doc.access_key}', fingerprint=doc.access_key)
        for company, kind in [(1,'SUPPLY_ISSUE'), (2,'SUPPLY_RECEIPT')]]
    for product, quantity, value, cost, delta in lines:
        _apply(operations[0], product, location, -quantity, -cost)
        receipt = _apply(operations[1], product, location, quantity, value)
        if receipt.cost_variance != delta:
            raise ValidationError(f'{product.sku}: diferença entre o custo da entrada e o das vendas.')
    posting = GroupInvoiceTransfer.objects.create(document=doc, location=location, outgoing=operations[0],
                                                   incoming=operations[1])
    agro_coverage.apply_coverage(actor, posting, rows)
    return posting


@login_required
@require_POST
def post_transfer(request, pk):
    try:
        action = request.POST.get('action')
        if action not in ('transfer','reverse'):
            raise ValidationError('Ação inválida.')
        transfer(request.user, pk, request.POST.get('location'), reverse=action=='reverse', reason=request.POST.get('reason',''),
                 approval=request.POST.get('approval', ''))
    except CoverageReview as review:
        return render(request, 'purchases/agro_coverage.html', review.context)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.success(request, 'Transferência registrada.' if action=='transfer' else 'Transferência estornada.')
    return redirect('agro_invoice_intake')

@transaction.atomic
def invoice_payables(actor, document_id, action, reason):
    from apps.finance.models import FinancialTitle
    from apps.finance.services import _cancel_titles
    from apps.core.services import audit

    master(actor)
    domain_lock()
    require_buyer(actor)
    posting = get_object_or_404(GroupInvoiceTransfer.objects.select_related('document__supplier','incoming'),
                                document_id=document_id, document__buyer_id=2)
    document = posting.document
    titles = posting.payables.filter(company_id=2)
    if action == 'cancel':
        if not titles.exists():
            raise ValidationError('Esta NF ainda não possui títulos.')
        _cancel_titles(actor, titles, reason)
        return
    if action != 'book' or hasattr(posting.incoming, 'reversal'):
        raise ValidationError('O lançamento exige transferência ativa.')
    if titles.filter(status='CANCELLED').exists():
        raise ValidationError('Os títulos desta NF já foram cancelados.')
    issues = installment_review(document.evidence)
    if issues:
        raise ValidationError(issues)
    created = []
    for position, term in enumerate(document.evidence['installments'], 1):
        title, new = FinancialTitle.objects.get_or_create(group_transfer=posting, external_id=str(position),
            defaults=dict(company_id=2, source='group_invoice', category='PRINCIPAL', direction='PAY',
                actor=actor, counterparty=document.supplier.name, date=date.fromisoformat(document.evidence['date']),
                amount=Decimal(term['amount']), due_date=date.fromisoformat(term['due']),
                description=f"NF {document.evidence['number']} / {document.evidence['series']} · parcela {position}"))
        if new:
            created.append(title.pk)
    if created:
        audit(actor, document, 'book_agro_invoice', after={'titles': created})


@login_required
@require_POST
def post_payables(request, pk):
    try:
        invoice_payables(request.user, pk, request.POST.get('action'), request.POST.get('reason',''))
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.success(request, 'Parcelas canceladas.' if request.POST.get('action') == 'cancel' else 'Parcelas registradas na Agro.')
    return redirect('agro_invoice_intake')
