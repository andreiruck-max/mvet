"""Recorded bank debits. No transfer is sent to a bank."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.services import audit
from apps.inventory.services import _fingerprint, domain_lock, number
from apps.sales.tax_access import require_agro_configuration
from .models import FinancialOperation as Operation, FinancialEntry, FinancialTitle, FinancialAccount
from .services import CENT, account_for, validate_date


def authorize(actor, undo=False):
    require_agro_configuration(actor, 'core.view_finance', 'core.operate_finance',
                               'core.reverse_finance' if undo else 'core.pay_titles')


@transaction.atomic
def debit(actor, key, reason, *, account_id=None, amount=None, title_id=None, payment=None,
          reverse_id=None, revision=None):
    authorize(actor, bool(reverse_id))
    domain_lock()
    today = timezone.localdate()
    validate_date(today, company_id=2)
    reason = reason.strip()
    if not reason or len(reason) > 450:
        raise ValidationError('Informe uma justificativa em até 450 caracteres.')
    fingerprint = _fingerprint([actor.pk, account_id, amount, title_id, getattr(payment, 'pk', None),
                                reverse_id, revision, reason])
    prior = Operation.objects.filter(key=key).first()
    if prior:
        if prior.fingerprint != fingerprint:
            raise ValidationError('Identificador já utilizado.')
        return prior
    title = None
    if title_id:
        title = FinancialTitle.objects.select_for_update().filter(
            pk=title_id, company_id=2, source='sale', status='OPEN', sale__status='CONFIRMED').first()
        if not title or title.revision != revision:
            raise ValidationError('Título alterado. Reabra a venda.')
    original = None
    if reverse_id:
        original = Operation.objects.filter(company_id=2, pk=reverse_id, reversal=None).first()
        if not original or not (
                title and original.kind == 'REFUND' and original.credit_title_id == title.pk or
                payment and original.kind == 'COMMISSION' and original.commission_payment_id == payment.reversal_of_id):
            raise ValidationError('Saída indisponível para estorno.')
        account_id = original.entries.get().account_id
        amount = original.actual
        label = f'Estorno #{original.pk}'
        kind = 'CASH_UNDO'
    elif title:
        amount = number(amount, CENT)
        operations = title.operations.filter(kind='SETTLEMENT', reversal=None)
        if operations.filter(date__gt=today).exists():
            raise ValidationError('Confira as baixas futuras antes do reembolso.')
        if amount > title.customer_credit:
            raise ValidationError('Reembolso superior ao crédito ou ao principal efetivamente recebido.')
        kind, label = 'REFUND', f'Reembolso venda #{title.sale_id}'
    elif payment and payment.amount > 0:
        kind, label, amount = 'COMMISSION', f'Comissão #{payment.pk}', payment.amount
    else:
        raise ValidationError('Saída sem origem.')
    try:
        account = account_for(account_id, today, active=not reverse_id, company_id=2)
    except FinancialAccount.DoesNotExist:
        raise ValidationError('Conta indisponível na Agro.')
    op = Operation.objects.create(company_id=2, key=key, fingerprint=fingerprint, actor=actor, date=today,
        kind=kind, actual=amount, reversal_of=original, commission_payment=payment,
        credit_title=title if not reverse_id else None, description=f'{label} · {reason}'[:500])
    FinancialEntry.objects.create(company_id=2, operation=op, account=account,
                                  amount=amount if original else -amount)
    if title:
        title.revision += 1
        title.save(update_fields=['revision'])
    audit(actor, op, 'agro_cash', {}, dict(account=account.pk, amount=str(amount), kind=kind,
                                          title=title_id, reason=reason, reversal=reverse_id))
    return op
