"""Explicit, audited automatic settlement. Never initiates a bank payment."""
from uuid import uuid4
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.utils import timezone
from apps.core.services import require, audit
from apps.inventory.services import domain_lock
from .models import FinancialTitle, DuePayment
from .services import ZERO, settle


def _post_balance(actor, title, account_id):
    return settle(actor=actor, company_id=title.company_id, key=uuid4(), title_id=title.pk, account_id=account_id,
                  date=title.due_date, principal=title.remaining, actual=title.remaining,
                  interest=ZERO, discount=ZERO, revision=title.revision)


@transaction.atomic
def confirm(*, actor, title_id, account_id, revision, cancel_schedule=False):
    require(actor, 'core.operate_finance')
    require(actor, 'core.pay_titles')
    domain_lock()
    title = FinancialTitle.objects.select_for_update().get(company_id=1,pk=title_id)
    if title.direction != 'PAY' or title.status != 'OPEN' or not title.remaining:
        raise ValidationError('Somente títulos a pagar com saldo podem ser baixados.')
    if title.revision != revision:
        raise ValidationError('O título foi alterado. Reabra para conferir o saldo e o vencimento.')
    if cancel_schedule:
        updated = DuePayment.objects.filter(title=title, enabled=True).update(
            enabled=False, message='Programação desativada.', updated_at=timezone.now())
        if not updated:
            raise ValidationError('Não há programação ativa para desativar.')
        title.revision += 1
        title.save(update_fields=['revision'])
        audit(actor, title, 'cancel_due_payment')
        return
    if title.due_date < timezone.localdate():
        raise ValidationError('Vencimento já passou. Use a baixa manual.')
    if not account_id:
        raise ValidationError('Selecione a conta para a baixa.')
    operation = _post_balance(actor, title, account_id)
    record, _ = DuePayment.objects.update_or_create(title=title, defaults={
        'actor': actor, 'account_id': account_id, 'enabled': False, 'operation': operation,
        'message': 'Pagamento registrado com a data do vencimento.'})
    audit(actor, record, 'confirm_due_payment', after={'operation': operation.pk})
    return operation


@transaction.atomic
def execute(pk):
    domain_lock()
    obj=DuePayment.objects.select_for_update(of=('self',)).select_related('title','account','actor').get(pk=pk)
    title=FinancialTitle.objects.select_for_update().get(company_id=1,pk=obj.title_id)
    if not obj.enabled or title.due_date>timezone.localdate():return
    if title.status!='OPEN' or not title.remaining:
        obj.enabled=False;obj.message='Encerrado: título cancelado ou já liquidado.';obj.save();return
    op = _post_balance(obj.actor, title, obj.account_id)
    obj.enabled=False;obj.operation=op;obj.message='Baixa no vencimento concluída.';obj.save()
    audit(obj.actor,obj,'execute_due_payment',after={'operation':op.pk})


def tick():
    # Bounded batch. Domain mutex serializes with manual payments and cancellation.
    for pk in DuePayment.objects.filter(enabled=True,title__due_date__lte=timezone.localdate()).order_by('title__due_date','pk').values_list('pk',flat=True)[:50]:
        try:execute(pk)
        except (ValidationError, PermissionDenied) as exc:
            message='Permissão para baixa automática indisponível.' if isinstance(exc,PermissionDenied) else '; '.join(exc.messages)
            DuePayment.objects.filter(pk=pk,enabled=True).update(enabled=False,message=message[:500])


@transaction.atomic
def confirm_agro(*, actor, title_id, account_id, revision):
    from apps.accounts.company_access import has_company_permission
    from .services import require_payment_context

    require_payment_context(actor, 2)
    for permission in ('core.operate_finance', 'core.pay_titles'):
        require(actor, permission)
        if not has_company_permission(actor, 2, permission):
            raise PermissionDenied
    domain_lock()
    title = FinancialTitle.objects.select_for_update().get(company_id=2, pk=title_id)
    if title.direction != 'PAY' or title.status != 'OPEN' or not title.remaining:
        raise ValidationError('Somente títulos a pagar com saldo podem ser baixados.')
    if title.revision != revision:
        raise ValidationError('O título foi alterado. Reabra para conferir o saldo e o vencimento.')
    if title.due_date < timezone.localdate():
        raise ValidationError('Vencimento já passou. Use a baixa manual.')
    operation = _post_balance(actor, title, account_id)
    audit(actor, title, 'confirm_due_payment', after={'operation': operation.pk, 'company': 2})
    return operation
