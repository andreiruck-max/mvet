"""Explicit link to the partner's consolidated, already accrued payable."""
from uuid import uuid5

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.access import master
from apps.core.services import audit
from apps.finance.editing import save_revision, snapshot
from apps.finance.models import FinancialTitle
from apps.finance.services import _cancel_titles
from apps.inventory.services import domain_lock
from .models import Payee, Payment, TitleLink
from .services import balance, pay, reverse_payment, ZERO


def candidates():
    return FinancialTitle.objects.filter(
        company_id=1, category='ACCRUED_COMMISSION', direction='PAY', source='manual', opening=False,
        sale=None, purchase_installment=None, status='OPEN', settled__lt=F('amount'),
        commission_link=None, expense=None)


def outstanding(payee):
    return FinancialTitle.objects.filter(company_id=payee.company_id, commission_link__payee=payee, status='OPEN',
                                         settled__lt=F('amount')).order_by('due_date', 'pk')


@transaction.atomic
def bind(*, actor, payee_id, title_id, revision, reason):
    from apps.finance.services import require_payment_context
    require_payment_context(actor, 1)
    master(actor)
    domain_lock()
    payee = Payee.objects.select_for_update().get(company_id=1, pk=payee_id, kind='PARTNER_PROFIT')
    title = candidates().select_for_update(of=('self',)).filter(pk=title_id, revision=revision).first()
    if not title or outstanding(payee).exists():
        raise ValidationError('Confira o título e o vínculo em aberto. Reabra a apuração.')
    if title.settled and title.settled > sum((p.amount for p in payee.payments.all()), ZERO):
        raise ValidationError('Registre primeiro as baixas anteriores no livro do parceiro.')
    if title.operations.filter(date__gt=timezone.localdate(), reversal__isnull=True).exists():
        raise ValidationError('Confira as baixas futuras antes de vincular.')
    if not reason.strip() or len(reason) > 500:
        raise ValidationError('Informe o motivo do vínculo.')
    link = TitleLink.objects.create(payee=payee, title=title, actor=actor, reason=reason)
    audit(actor, title, 'commission_link', {}, {'payee_id': payee.pk, 'reason': reason})
    reconcile(payee, actor, reason)
    return link


def reconcile(payee, actor, reason):
    """Caller holds domain lock. Preserve every settled principal and its bank entries."""
    titles = list(outstanding(payee).select_for_update())
    if not titles:
        return
    available = max(ZERO, balance(payee))
    # A reversal can reopen an older title. Only the last absorbs any extra credit.
    for title in titles:
        remaining = available if title == titles[-1] else min(available, title.remaining)
        available -= remaining
        target = title.settled + remaining
        if target == title.amount:
            continue
        if not target:
            _cancel_titles(actor, FinancialTitle.objects.filter(pk=title.pk), reason)
        else:
            before = snapshot(title)
            title.amount = target
            save_revision(title, actor, reason, before, ['amount', 'revision'], commission_sync=True)


def record_settlement(title, operation, actor):
    if not hasattr(title, 'commission_link'):
        return
    if operation.date > timezone.localdate() or operation.interest or operation.discount:
        raise ValidationError('Baixe a comissão na data efetiva, pelo valor líquido, sem juros ou descontos.')
    pay(actor=actor, payee_id=title.commission_link.payee_id, amount=operation.principal,
        date=operation.date, period=operation.date, method=f'Título {title.pk}',
        key=uuid5(operation.key, 'commission-payment'), reason=f'Baixa do título {title.pk}',
        operation_id=operation.pk)


def undo_settlement(title, operation, reversal, actor, reason):
    if not hasattr(title, 'commission_link'):
        return
    original = Payment.objects.filter(command__key=uuid5(operation.key, 'commission-payment'),
                                      payee=title.commission_link.payee).first()
    if original:
        reverse_payment(actor=actor, payment_id=original.pk, date=reversal.date, reason=reason,
                        key=uuid5(reversal.key, 'commission-reversal'), operation_id=operation.pk)
    else:
        # Pre-link settlement. Its historical manual payment has no proven operation ID.
        reconcile(title.commission_link.payee, actor, reason)
