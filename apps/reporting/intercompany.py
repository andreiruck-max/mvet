"""Reconcile internal documents and trace their spread at local moving average."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.db.models import Prefetch, Q

from apps.inventory.models import StockMovement
from apps.inventory.services import _fingerprint, quant
from apps.purchases.models import GroupInvoiceTransfer
from apps.sales.models import AgroCoverage, AgroReturn, GroupReview, Sale, SupplyPosting

ZERO = Decimal(0)


@dataclass
class Invoice:
    seller: int
    key: str
    number: str
    series: str
    day: date
    amount: Decimal
    legs: list = field(default_factory=list)
    complete: bool = True
    source: list = field(default_factory=list)
    review: GroupReview | None = None

    @property
    def cost(self):
        return sum((-out.value for out, _, _ in self.legs), ZERO)

    @property
    def digest(self):
        return _fingerprint([self.seller, self.key, self.day, self.amount,
                             sorted(out.pk for out, _, _ in self.legs)])

    @property
    def tax(self):
        if self.review and self.review.decision == 'TAX' and self.review.source_digest == self.digest:
            return self.review.amount
        return None


def invoices(seller=None, *, cutoff=None):
    docs = {}
    if seller != 2:
        links = AgroCoverage.objects.select_related('consumption__item__sale', 'consumption__movement')
        active = Q(incoming__reversal__isnull=True)
        if cutoff:
            active = (active | Q(incoming__reversal__date__gt=cutoff)) & Q(incoming__date__lte=cutoff)
        transfers = GroupInvoiceTransfer.objects.filter(active).select_related(
            'document').prefetch_related('outgoing__movements', 'incoming__movements',
                                         Prefetch('coverages', queryset=links))
        for transfer in transfers:
            info = transfer.document.evidence
            doc = Invoice(1, transfer.document.access_key, info['number'], info['series'],
                          date.fromisoformat(info['date']), Decimal(info['total']))
            covered = defaultdict(list)
            for link in transfer.coverages.all():
                covered[link.consumption.movement.product_id].append(
                    (link.consumption.item.sale.date, link.quantity, link.documented))
            receipts = {m.product_id: m for m in transfer.incoming.movements.all()}
            for out in transfer.outgoing.movements.all():
                doc.legs.append((out, receipts[out.product_id], covered[out.product_id]))
            docs[doc.key] = doc
    if seller != 1:
        active = Q(reversal=None)
        if cutoff:
            active = (active | Q(reversal__incoming__operation__date__gt=cutoff)) & Q(incoming__operation__date__lte=cutoff)
        postings = SupplyPosting.objects.filter(active, reversal_of=None).select_related(
            'outgoing', 'incoming', 'match__purchase__bling_import', 'match__origin__consumption__item__sale')
        per_line = defaultdict(Decimal)
        for post in postings:
            match = post.match
            purchase = match.purchase
            doc = docs.setdefault(match.access_key, Invoice(
                post.outgoing.company_id, match.access_key, purchase.document, purchase.series,
                purchase.date, purchase.total))
            sale = match.origin.consumption.item.sale
            doc.legs.append((post.outgoing, post.incoming, [(sale.date, match.quantity, match.documented)]))
            per_line[doc.key, match.position] += match.quantity
            doc.complete &= purchase.revision == match.purchase_revision
            doc.source = purchase.bling_import.approved_source['items']
        for doc in docs.values():
            if doc.seller == 2:
                doc.complete &= all(per_line[doc.key, i] == Decimal(item['quantity'])
                                    for i, item in enumerate(doc.source, 1))
    reviews = GroupReview.objects.filter(sale=None, access_key__in=docs)
    active_review = Q(successor=None)
    if cutoff:
        reviews = reviews.filter(created_at__date__lte=cutoff)
        active_review |= Q(successor__created_at__date__gt=cutoff)
    for review in reviews.filter(active_review):
        if docs[review.access_key].seller == review.company_id:
            docs[review.access_key].review = review
    return docs


def manual_sales(owner, start, end):
    return Sale.objects.filter(company_id=owner, status='CONFIRMED', source='manual',
                               date__range=(start, end), bling_import__isnull=True).order_by('date', 'pk')


def sale_digest(sale):
    return _fingerprint([sale.pk, sale.company_id, sale.revision, sale.stock_operation_id, sale.revenue])


def pending_sales(owner, start, end):
    reviews = {r.sale_id: r for r in GroupReview.objects.filter(company_id=owner, successor=None,
               sale__date__range=(start, end))}
    for sale in manual_sales(owner, start, end):
        review = reviews.get(sale.pk)
        if review and review.source_digest == sale_digest(sale):
            if review.decision == 'EXTERNAL':
                continue
            sale.internal_key = review.access_key
        yield sale


@dataclass
class Trace:
    balances: dict = field(default_factory=lambda: defaultdict(Decimal))
    realized: dict = field(default_factory=lambda: defaultdict(Decimal))
    warnings: set = field(default_factory=set)


def trace(docs, *, cutoff=None):
    """Only the internal difference travels with units. Original ledgers are untouched."""
    result = Trace()
    if not docs:
        return result
    receipts = {}
    values = {}
    for doc in docs.values():
        for out, inc, covered in doc.legs:
            receipts[inc.pk] = (out, covered, doc)
            values[inc.pk] = inc.value + inc.cost_variance
    if not receipts:
        result.warnings.add('Fornecimento sem movimentos vinculados.')
        return result
    first = min(out.pk for out, _, _ in receipts.values())
    # Preserve posting order even for backdated sales. Returns restore the original share.
    movements = StockMovement.objects.filter(pk__gte=first).order_by('pk').values_list(
        'pk', 'operation_id', 'operation__kind', 'operation__date', 'operation__reversal_of_id',
        'operation__reversal__id', 'company_id', 'product_id', 'location_id', 'local_before_quantity',
        'quantity', 'operation__sale_confirmation__date', 'operation__reversal_of__kind', 'operation__reversal__date')
    if cutoff:
        movements = movements.filter(operation__date__lte=cutoff)
    released = defaultdict(Decimal)
    carried = defaultdict(Decimal)
    partial = {leg['receipt']: (leg['issue'], Decimal(leg['quantity']))
               for legs in AgroReturn.objects.values_list('legs', flat=True).iterator() for leg in legs}
    issued = {}
    returned = defaultdict(Decimal)
    active_issues = {out.pk for out, _, _ in receipts.values()}
    for pk, op, kind, day, prior, undone, owner, product, location, before, qty, sold, prior_kind, reversed_on in movements.iterator():
        if cutoff and reversed_on and reversed_on > cutoff:
            undone = None
        cell = owner, product, location
        if prior_kind in ('SUPPLY_ISSUE', 'SUPPLY_RECEIPT', 'TRANSFER', 'SPLIT', 'REVALUE'):
            continue
        if undone and kind in ('TRANSFER', 'SPLIT', 'REVALUE'):
            continue
        if kind == 'SUPPLY_ISSUE' and pk not in active_issues:
            continue
        if kind == 'SUPPLY_RECEIPT':
            if pk not in receipts:
                continue
            out, links, doc = receipts[pk]
            # Reverse supplies settle a shortage completely. External acquisition
            # charges on that purchase are not internal revenue.
            original = -out.value - released[out.operation_id, product, location]
            if doc.seller == 2:
                if doc.complete:
                    result.realized[links[0][0]] -= original
                else:
                    result.warnings.add('Fornecimento inverso parcial ou alterado. Confira a NF ' + str(doc.number))
                continue
            used = allocated = documented = ZERO
            for sale_day, units, amount in links:
                used += units
                share = quant(original * used / qty)
                result.realized[sale_day] += amount - (share - allocated)
                allocated = share
                documented += amount
            # Movement value includes provisional inventory. Restore the fiscal total.
            result.balances[cell] += values[pk] - documented - (original - allocated)
            continue
        if prior_kind == 'PARTIAL_RETURN' or kind == 'PARTIAL_RETURN' and undone:
            continue
        if prior and kind != 'SALE_OUT':
            restored = released.pop((prior, product, location), ZERO)
            if restored and before < 0:
                result.warnings.add('Devolução sobre saldo negativo. Conferir a destinação da margem.')
            result.balances[cell] += restored
            continue
        if kind in ('TRANSFER', 'SPLIT') and qty > 0:
            transported = carried.pop(op, ZERO)
            if transported and before < 0:
                result.warnings.add('Transferência de saldo com margem para depósito negativo. Revisar a origem.')
            result.balances[cell] += transported
            continue
        if kind == 'PARTIAL_RETURN':
            if pk not in partial:
                result.warnings.add('Devolução sem vínculo de origem. Conferir o estoque.')
                continue
            issue, units = partial[pk]
            if issue in issued:
                volume, margin, original_day = issued[issue]
                used = returned[issue]
                restored = quant(margin * (used + units) / volume) - quant(margin * used / volume)
                returned[issue] += units
                result.balances[cell] += restored
                result.realized[original_day] -= restored
                if before < 0:
                    result.warnings.add('Devolução sobre saldo negativo. Conferir a destinação da margem.')
            continue
        spread = result.balances.get(cell, ZERO)
        if not spread:
            continue
        if kind in ('RECONCILE', 'REVALUE'):
            result.warnings.add('Reavaliação ou conciliação com margem pendente. Revisar o custo de origem.')
        if qty >= 0:
            continue
        if before is None or before <= 0:
            result.warnings.add('Saldo anterior insuficiente para rastrear a margem.')
            continue
        part = spread if -qty >= before else quant(spread * -qty / before)
        result.balances[cell] -= part
        released[op, product, location] += part
        if kind in ('TRANSFER', 'SPLIT'):
            carried[op] += part
        elif kind == 'SALE_OUT' and not undone:
            issued[pk] = (-qty, part, sold or day)
            result.realized[sold or day] += part
        elif kind != 'SUPPLY_ISSUE' and not undone and part:
            result.warnings.add('Saída avulsa com margem interna. Conferir a classificação da baixa.')
    for doc in docs.values():
        if doc.seller == 2 and doc.complete:
            # Distribute invoice revenue by documented amounts with cumulative rounding.
            total = sum(leg[2][0][2] for leg in doc.legs)
            if not total:
                if doc.amount:
                    result.warnings.add('NF sem base para ratear o fornecimento inverso.')
                continue
            running = assigned = ZERO
            for _, _, links in doc.legs:
                sale_day, _, amount = links[0]
                running += amount
                share = quant(doc.amount * running / total)
                result.realized[sale_day] += share - assigned
                assigned = share
    return result


def supplier_rows(owner, start, end, docs=None):
    """Only confirmed internal documents add supplier results. Never count a linked sale twice."""
    docs = invoices(owner) if docs is None else docs
    period = [doc for doc in docs.values() if doc.seller == owner and start <= doc.day <= end]
    if not period:
        return []
    duplicates = set(Sale.objects.filter(company_id=owner, status='CONFIRMED',
        bling_import__access_key__in=[doc.key for doc in period]).values_list('bling_import__access_key', flat=True))
    duplicates.update(GroupReview.objects.filter(company_id=owner, successor=None,
        sale__status='CONFIRMED', decision='INTERNAL').values_list('access_key', flat=True))
    rows = []
    for doc in period:
        problem = ''
        if doc.key in duplicates:
            problem = 'Venda em duplicidade'
        elif not doc.complete:
            problem = 'Nota incompleta'
        elif doc.tax is None:
            problem = 'Imposto pendente'
        rows.append(dict(day=doc.day, number=doc.number, series=doc.series, key=doc.key,
                         seller=owner, revenue=doc.amount, cmv=doc.cost, tax_amount=doc.tax,
                         contribution=None if problem else doc.amount - doc.cost - doc.tax, problem=problem))
    return rows
