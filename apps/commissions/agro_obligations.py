"""Agro only. Link a pre-existing payable without issuing another debt or bank debit."""
from uuid import uuid5

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from apps.accounts.access import master
from apps.core.services import audit
from apps.finance.editing import save_revision, snapshot
from apps.finance.models import FinancialTitle
from apps.finance.services import _cancel_titles, require_payment_context
from apps.inventory.services import domain_lock
from . import agro
from .models import AgroPartner, AgroPayment, AgroPlan, AgroTitleLink
from .services import ZERO, reason_check


def partners():
    # A legacy channel can have a profit plan without an individual profile.
    return AgroPartner.objects.filter(Q(profile__kind='PARTNER_PROFIT') | Q(
        profile__isnull=True, pk__in=AgroPlan.objects.filter(sale__company_id=2,
            rule__basis='PROFIT').values('rule__partner_id')))


def candidates():
    return FinancialTitle.objects.filter(company_id=2, direction='PAY', source='manual', opening=False,
        category='ACCRUED_COMMISSION', status='OPEN', settled__lt=F('amount'),
        agro_commission_link=None, commission_link=None, sale=None, purchase_installment=None,
        expense=None, group_transfer=None).order_by('due_date', 'pk')


def outstanding(partner):
    return FinancialTitle.objects.filter(company_id=2, agro_commission_link__partner=partner,
        status='OPEN', settled__lt=F('amount')).order_by('due_date', 'pk')


def authorize(actor):
    master(actor)
    agro.manage(actor)
    require_payment_context(actor, 2)


@transaction.atomic
def bind(actor, partner_id, title_id, revision, reason):
    authorize(actor)
    domain_lock()
    reason = reason_check(reason)
    partner = partners().select_for_update(of=('self',)).filter(pk=partner_id).first()
    title = candidates().select_for_update(of=('self',)).filter(pk=title_id, revision=revision).first()
    if not partner or not title or outstanding(partner).exists():
        raise ValidationError('Confira o título, a versão e o vínculo em aberto da Agro.')
    if title.operations.filter(date__gt=timezone.localdate(), reversal__isnull=True).exists():
        raise ValidationError('Confira as baixas futuras antes de vincular.')
    if title.settled:
        paid = AgroPayment.objects.filter(partner=partner, title_operation=None).aggregate(total=Sum('amount'))
        if title.settled > (paid['total'] or ZERO):
            raise ValidationError('Registre as baixas anteriores no livro do parceiro antes de vincular.')
    link = AgroTitleLink.objects.create(partner=partner, title=title, actor=actor, reason=reason)
    audit(actor, title, 'agro_commission_link', after=dict(company_id=2, partner_id=partner.pk, reason=reason))
    reconcile(partner, actor, reason)
    return link


def reconcile(partner, actor, reason):
    """Under the domain lock. Reversed settlements can reopen multiple payables."""
    titles = list(outstanding(partner).select_for_update(of=('self',)))
    if not titles:
        return
    available = max(ZERO, agro.positions([partner])[partner.pk]['balance'])
    for title in titles:
        amount = available if title == titles[-1] else min(available, title.remaining)
        available -= amount
        target = title.settled + amount
        if title.amount == target:
            continue
        if target:
            before = snapshot(title)
            title.amount = target
            save_revision(title, actor, reason[:500], before, ['amount', 'revision'], commission_sync=True)
        else:
            _cancel_titles(actor, FinancialTitle.objects.filter(pk=title.pk, company_id=2), reason[:500])


def reconcile_sale(sale, actor, reason):
    if sale.company_id != 2:
        return
    partner = AgroPartner.objects.filter(pk__in=AgroPlan.objects.filter(
        sale_id=sale.pk, sale__company_id=2).values('rule__partner_id'), title_links__isnull=False).first()
    if partner:
        reconcile(partner, actor, reason)


@transaction.atomic
def refresh(actor, partner):
    authorize(actor)
    domain_lock()
    reconcile(partner, actor, 'Conferência do saldo liberado até hoje')
    audit(actor, partner, 'agro_commission_title_review', after={'company_id': 2})


def record_settlement(title, operation, actor):
    if title.source == 'sale':
        reconcile_sale(title.sale, actor, 'Recebimento na venda da Agro')
        return
    link = getattr(title, 'agro_commission_link', None)
    if not link:
        return
    if operation.date > timezone.localdate() or operation.interest or operation.discount:
        raise ValidationError('Baixe a comissão na data efetiva, sem juros ou descontos.')
    if operation.date < timezone.localdate():
        from .agro_closing import as_of
        rows, paid = as_of(link.partner, operation.date)
        if operation.principal > sum((r[2] for r in rows.values()), ZERO) - paid:
            raise ValidationError('Saldo insuficiente na data do pagamento.')
    agro.record(actor, link.partner, uuid5(operation.key, 'agro-commission-payment'),
                operation.principal, f'Baixa do título #{title.pk}', operation=operation)


def undo_settlement(title, operation, reversal, actor, reason):
    if title.source == 'sale':
        reconcile_sale(title.sale, actor, 'Estorno de recebimento na venda da Agro')
        return
    link = getattr(title, 'agro_commission_link', None)
    if not link:
        return
    agro.manage(actor)
    original = AgroPayment.objects.filter(title_operation=operation, partner=link.partner).first()
    if original:
        agro.record(actor, link.partner, uuid5(reversal.key, 'agro-commission-reversal'),
                    None, reason, reverse_id=original.pk, operation=reversal)
    else:
        # No proven mapping for settlements made before the link.
        reconcile(link.partner, actor, reason)
