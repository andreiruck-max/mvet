"""Reconstruct end-of-month balances as known at each cutoff."""
from collections import defaultdict
from copy import copy
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.services import audit
from apps.finance.models import FinancialOperation
from apps.inventory.services import domain_lock
from apps.sales.models import SaleCorrection
from .agro import manage, release
from .models import AgroClosing, AgroPayment, AgroPlan

ZERO = Decimal('0.00')


def as_of(partner, end, *, contracts=None, cash=None):
    # Cash must have been both recorded and effective before closing.
    receipts = FinancialOperation.objects.filter(
        company_id=2, title__company_id=2, title__sale__agro_plan__rule__partner=partner,
        kind='SETTLEMENT', status='POSTED', created_at__date__lte=end, date__lte=end
    ).filter(Q(reversal=None) | Q(reversal__date__gt=end) | Q(reversal__created_at__date__gt=end))
    totals = dict(receipts.order_by().values('title__sale_id').annotate(
        total=Sum('principal')).values_list('title__sale_id', 'total'))
    # A sale may have receipts before a plan exists. Keep that principal
    # separate from the commission opening balance, which is still zero.
    if cash is not None:
        cash.update(totals)
    changes = {}
    for pk, before in SaleCorrection.objects.filter(
            company_id=2, sale__agro_plan__rule__partner=partner, created_at__date__gt=end
    ).order_by('pk').values_list('sale_id', 'before'):
        changes.setdefault(pk, before)
    rows = {}
    plans = AgroPlan.objects.filter(rule__partner=partner, sale__company_id=2,
        sale__confirmed_at__date__lte=end).filter(
        Q(assigned_at__isnull=True) | Q(assigned_at__date__lte=end)
    ).select_related('sale', 'rule').order_by('pk')
    from .agro_contracts import with_conditions
    for plan in with_conditions(plans, end):
        sale = copy(plan.sale)
        if plan.assigned_customer:
            sale.customer_name = plan.assigned_customer
        contract = plan.contract
        if sale.cancelled_at and timezone.localtime(sale.cancelled_at).date() > end:
            sale.status = 'CONFIRMED'
        if sale.pk in changes:
            for field in ('commission', 'products_amount', 'discount', 'shipping_received'):
                setattr(sale, field, Decimal(changes[sale.pk][field]))
        received = totals.get(sale.pk, ZERO)
        if contracts is not None:
            contracts.append((sale, contract, received))
        rows[sale.pk] = (sale.reference, received, release(sale, received, contract.basis, terms=contract.terms))
    paid = AgroPayment.objects.filter(partner=partner, created_at__date__lte=end).aggregate(
        total=Sum('amount'))['total'] or ZERO
    return rows, paid


def calculate(partner, month):
    end = min(timezone.localdate(), (month + timedelta(days=32)).replace(day=1) - timedelta(days=1))
    prior_cash = {}
    prior, paid_before = as_of(partner, month - timedelta(days=1), cash=prior_cash)
    current, paid_total = as_of(partner, end)
    opening = sum((row[2] for row in prior.values()), ZERO) - paid_before
    positive = negative = ZERO
    lines = []
    for pk, (reference, principal, released) in current.items():
        _, old_principal, previous = prior.get(pk, ('', prior_cash.get(pk, ZERO), ZERO))
        difference = released - previous
        if not difference and principal == old_principal:
            continue
        positive += max(difference, ZERO)
        negative += min(difference, ZERO)
        lines.append(dict(sale=pk, reference=reference, principal=str(principal-old_principal),
                          previous=str(previous), released=str(released), difference=str(difference)))
    paid = paid_total - paid_before
    return dict(opening=str(opening), positive=str(positive), negative=str(negative), paid=str(paid),
                balance=str(opening + positive + negative - paid), lines=lines, end=end.isoformat())


@transaction.atomic
def report(actor, partner, month, *, close=False):
    manage(actor)
    domain_lock()
    current = timezone.localdate().replace(day=1)
    if month.day != 1 or month > current or month.year < 2026:
        raise ValidationError('Competência inválida.')
    saved = AgroClosing.objects.filter(partner=partner, month=month).first()
    if saved:
        return saved.snapshot, saved
    if close and month >= current:
        raise ValidationError('O mês em curso permite apenas conferência.')
    snapshot = calculate(partner, month)
    if close:
        saved = AgroClosing.objects.create(partner=partner, month=month, actor=actor, snapshot=snapshot)
        audit(actor, saved, 'agro_commission_close', {}, dict(month=str(month), partner=partner.pk,
                                                           balance=snapshot['balance']))
    return snapshot, saved
