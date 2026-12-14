"""Read-only projection of nonstock invoice items and the original supplier installments."""
from decimal import Decimal
from types import SimpleNamespace

from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.purchases.models import PurchaseItem

from apps.purchases.services import allocation
NATURES = ('OPERATING', 'FINANCIAL', 'NONE', 'DEPRECIATION')


def items(*, company_id=1):
    return PurchaseItem.objects.filter(company_id=company_id,purchase__company_id=company_id,moves_stock=False, purchase__status__in=('ORDERED', 'RECEIVED')).annotate(
        competence=Coalesce('expense_override__competence', 'expense_date', 'purchase__date'),
        snapshot=Coalesce('expense_override__snapshot', 'category_snapshot'),
    ).filter(Q(snapshot__nature__in=NATURES) | Q(snapshot={}) | Q(snapshot__nature='UNCLASSIFIED'))


def installment_shares(purchase):
    lines = list(purchase.items.all())
    # Only supplier-invoice components fund supplier installments. External
    # freight and entry taxes have other creditors, credits reduce economic cost.
    freight_basis = [(line.subtotal-line.discount) if line.moves_stock else Decimal(0) for line in lines]
    freight = allocation(freight_basis, purchase.external_freight) if purchase.external_freight else [0]*len(lines)
    weights = [line.allocated_total + line.nonstock_total - line.st - line.difal +
               line.recoverable_tax - share for line,share in zip(lines,freight)]
    schedule = {line.pk: [] for line in lines}
    installments = list(purchase.installments.all())
    titles = [part.financial_title for part in installments if hasattr(part,'financial_title') and part.financial_title.status == 'OPEN']
    available = allocation(weights, sum((title.amount for title in titles), Decimal(0))) if titles else []
    def add_shares(title, label, amounts):
        for line, amount, paid in zip(lines, amounts, allocation(amounts, title.settled)):
            if amount:
                schedule[line.pk].append(SimpleNamespace(title=title, number=label, amount=amount,
                    paid=paid, remaining=amount-paid, due=title.due_date))

    for installment in installments:
        title = getattr(installment, 'financial_title', None)
        if not title or title.status != 'OPEN':
            continue
        amounts = allocation(available, title.amount)
        available = [rest-used for rest,used in zip(available,amounts)]
        add_shares(title, installment.number, amounts)
    for tax in purchase.tax_obligations.all():
        if tax.title.status == 'OPEN':
            basis = [getattr(line,tax.kind.lower()) for line in lines]
            add_shares(tax.title,tax.kind,allocation(basis,tax.title.amount))
    return schedule


def filtered_items(data, start, end, *, company_id=1):
    if data.get('origin') not in (None, '', 'Compra') or data.get('status') == 'cancelled' or data.get('cost_center'):
        return items(company_id=company_id).none()
    qs = items(company_id=company_id)
    if company_id == 2 and data.get('invoice'):
        qs = qs.filter(purchase_id=data['invoice'])
    if start:
        qs = qs.filter(competence__gte=start)
    if end:
        qs = qs.filter(competence__lte=end)
    if data.get('supplier'):
        qs = qs.filter(purchase__supplier=data['supplier'])
    if data.get('q'):
        term = data['q']
        qs = qs.filter(Q(name_snapshot__icontains=term) | Q(purchase__document__icontains=term) |
                       Q(purchase__supplier__legal_name__icontains=term) | Q(purchase__supplier__trade_name__icontains=term))
    today = timezone.localdate()
    status = data.get('status')
    if status == 'future':
        qs = qs.filter(competence__gt=today)
    if data.get('category'):
        qs = qs.filter(snapshot__path__contains=[{'id':data['category'].pk}])
    if status == 'unclassified':
        qs = qs.filter(Q(snapshot={}) | Q(snapshot__nature__in=('NONE','UNCLASSIFIED')))
    return qs


def purchase_rows(data, start, end, *, company_id=1):
    today = timezone.localdate()
    status = data.get('status')
    qs = filtered_items(data,start,end,company_id=company_id).select_related('purchase__supplier', 'purchase__bling_import').prefetch_related(
        'purchase__items', 'purchase__installments__financial_title', 'purchase__tax_obligations__title')
    previous = None
    for item in qs.order_by('purchase_id', 'pk'):
        purchase = item.purchase
        if previous != purchase.pk:
            schedule = installment_shares(purchase)
            previous = purchase.pk
        parts = schedule[item.pk]
        pending = sum(p.remaining for p in parts)
        overdue = sum(p.remaining for p in parts if p.due < today)
        if ((status == 'paid' and (pending or not parts)) or
                (status == 'pending' and not pending) or (status == 'overdue' and not overdue)):
            continue
        yield SimpleNamespace(pk=item.pk, purchase=purchase, origin='Compra', competence=item.competence,
            category_snapshot=item.snapshot, description=item.name_snapshot, counterparty=str(purchase.supplier),
            amount=item.nonstock_total, parts=parts, paid=sum(p.paid for p in parts), pending=pending, overdue=overdue,
            status='ACTIVE', title_id=None, due=min((p.due for p in parts if p.remaining), default=max((p.due for p in parts),default=None)),
            situation=('Sem obrigação financeira' if not parts else 'Paga' if not pending else
                       'Parcial' if any(p.paid for p in parts) else 'Pendente'))
