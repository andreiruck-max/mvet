"""Full open balances from the Agro collection agenda, one posting per selection."""
from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.services import audit
from apps.inventory.services import domain_lock
from apps.sales.tax_access import require_agro_configuration
from . import installments, services
from .models import FinancialTitle, FinancialAccount

ROW = 'finance.agro.batch.row.v1'
BATCH = 'finance.agro.batch.confirm.v1'


def authorize(actor):
    require_agro_configuration(actor, 'core.view_finance', 'core.operate_finance', 'core.receive_titles')


def selection(actor, line):
    return signing.dumps([actor.pk, line.pk, line.revision, getattr(line, 'term_number', None)], salt=ROW)


def read(token, salt):
    try:
        return signing.loads(token, salt=salt, max_age=1800)
    except signing.BadSignature:
        raise ValidationError('Seleção inválida ou expirada. Reabra a agenda.')


def preview(actor, tokens, account, day):
    authorize(actor)
    if not 1 <= len(tokens) <= 40:
        raise ValidationError('Selecione de 1 a 40 vencimentos na página.')
    selected = []
    for token in tokens:
        user, pk, revision, term = read(token, ROW)
        if actor.pk != user or (pk, revision, term) in selected:
            raise ValidationError('Seleção repetida ou de outro usuário.')
        selected.append((pk, revision, term))
    rows = snapshot(selected, account, day)
    payload = dict(actor=actor.pk, account=account.pk, name=account.name, day=str(day), rows=rows)
    return signing.dumps(payload, salt=BATCH, compress=True), rows


def snapshot(selected, account, day, *, lock=False):
    services.validate_date(day, future=True, company_id=2)
    if account.company_id != 2 or not account.active or day < account.opening_date:
        raise ValidationError('Confira a conta da Agro e a data de abertura.')
    titles = FinancialTitle.objects.filter(
        pk__in=[s[0] for s in selected], company_id=2, direction='RECEIVE', source='sale',
        status='OPEN', sale__company_id=2, sale__status='CONFIRMED', date__lte=day).order_by('pk')
    if lock:
        titles = titles.select_for_update()
    rows = []
    for title in installments.with_receipts(titles):
        parts = installments.breakdown(title) or [
            dict(number=None, due=title.next_due, balance=title.remaining)]
        for part in parts:
            if part['balance'] > 0 and (title.pk, title.revision, part['number']) in selected:
                rows.append(dict(title=title.pk, revision=title.revision, term=part['number'],
                                 due=str(part['due']), amount=str(part['balance']),
                                 customer=title.counterparty, description=title.description))
    if len(rows) != len(selected):
        raise ValidationError('Seleção desatualizada ou data anterior à venda. Confira a agenda.')
    return rows


@transaction.atomic
def confirm(actor, token):
    authorize(actor)
    data = read(token, BATCH)
    if data['actor'] != actor.pk:
        raise ValidationError('A prévia pertence a outro usuário.')
    domain_lock()
    account = FinancialAccount.objects.select_for_update().filter(pk=data['account'], company_id=2).first()
    if not account or account.name != data['name']:
        raise ValidationError('A conta mudou. Confira a agenda.')
    day = date.fromisoformat(data['day'])
    selected = [(r['title'], r['revision'], r['term']) for r in data['rows']]
    rows = snapshot(selected, account, day, lock=True)
    if rows != data['rows']:
        raise ValidationError('O lote mudou. Gere outra prévia.')
    revisions = {}
    operations = []
    for row in rows:
        pk = row['title']
        revision = revisions.get(pk, row['revision'])
        amount = Decimal(row['amount'])
        op = services.settle(actor=actor, company_id=2, account_id=account.pk, title_id=pk,
                             date=day, revision=revision, key=uuid4(), receipt_number=row['term'],
                             principal=amount, actual=amount, interest=Decimal(0), discount=Decimal(0))
        revisions[pk] = revision + 1
        operations.append(op.pk)
    audit(actor, account, 'agro_batch_receipts', after={
        'company_id':2, 'date':data['day'], 'operations':operations,
        'total':str(sum(Decimal(row['amount']) for row in rows))})
    return len(operations)
