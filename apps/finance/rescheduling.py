"""Versioned changes to due dates, without rewriting the obligation."""
from datetime import date

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.accounts.access import master
from apps.core.services import audit
from apps.inventory.services import domain_lock
from apps.sales.tax_access import require_agro_configuration
from .installments import breakdown, effective_dates
from .models import FinancialTitle, ReceiptReschedule

SALT = 'finance.agro.reschedule.v1'


def authorize(actor):
    master(actor)
    require_agro_configuration(actor, 'core.view_finance', 'core.operate_finance', 'core.receive_titles')


def terms(title):
    return breakdown(title) or [dict(number=1, due=effective_dates(title)[0], balance=title.remaining)]


def proposal(actor, title, revision, dates, reason):
    authorize(actor)
    if (title.company_id != 2 or title.direction != 'RECEIVE' or title.source != 'sale'
            or title.status != 'OPEN' or title.sale.status != 'CONFIRMED'
            or title.revision != revision or not title.remaining):
        raise ValidationError('Título alterado ou sem saldo. Reabra o recebível.')
    rows = terms(title)
    if not reason.strip() or len(reason) > 300 or len(rows) != len(dates):
        raise ValidationError('Confira o motivo e as parcelas.')
    previous = None
    for row, due in zip(rows, dates):
        if due < title.date or previous and due <= previous:
            raise ValidationError('Informe datas crescentes a partir da venda.')
        if not row['balance'] and due != row['due']:
            raise ValidationError('Não altere parcelas sem saldo.')
        previous = due
    before = [str(row['due']) for row in rows]
    after = [str(due) for due in dates]
    if before == after:
        raise ValidationError('Altere pelo menos um vencimento.')
    return dict(actor_id=actor.pk, title_id=title.pk, revision=revision+1, reason=reason.strip(),
                balances=[str(row['balance']) for row in rows], before=before, after=after)


@transaction.atomic
def confirm(actor, sale_id, token):
    authorize(actor)
    try:
        data = signing.loads(token, salt=SALT, max_age=1800)
    except signing.BadSignature:
        raise ValidationError('Prévia inválida ou expirada. Confira novamente.')
    domain_lock()
    title = FinancialTitle.objects.select_for_update().filter(
        pk=data['title_id'], sale_id=sale_id, company_id=2, sale__company_id=2).first()
    if not title or data != proposal(actor, title, data['revision']-1,
                                     [date.fromisoformat(d) for d in data['after']], data['reason']):
        raise ValidationError('A prévia mudou. Reabra o recebível.')
    title.revision += 1
    title.save(update_fields=['revision'])
    ReceiptReschedule.objects.create(**data)
    audit(actor, title, 'reschedule_agro_receivable', {'dates':data['before']}, data)
