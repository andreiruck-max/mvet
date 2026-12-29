"""Synthetic pre-upgrade records, never use a live Bling connection."""
from django.utils import timezone


def exercise_copy(fixture):
    from apps.integrations.models import (
        BlingConnection, BlingBankAccount, BlingBankLink, BlingBankDay, BlingBankRun,
        BlingBankStaging, BlingComparisonCache,
    )
    from bling_copy import UnfinishedComparison, prepare_copy

    now = timezone.now()
    day = fixture.company.cutover_date
    identity = BlingConnection.objects.create(pk=1, issuer='12345678000195', tokens='synthetic',
                                              expires_at=now, last_request_at=now, last_sync_at=now)
    account = BlingBankAccount.objects.create(connection=identity, external_id='lab', description='Laboratório')
    link = BlingBankLink.objects.create(account=fixture.account, external=account, actor=fixture.actor,
                                       start_date=day, automatic=False)
    BlingBankDay.objects.create(link=link, date=day, checked_at=now)
    run = BlingBankRun.objects.create(link=link, actor=fixture.actor, start=day, end=day)
    BlingBankStaging.objects.create(run=run, external_id='partial', data={'partial': True})
    BlingComparisonCache.objects.create(actor=fixture.actor, payload={'temporary': True})
    for status in ('QUEUED', 'RUNNING', 'DONE', 'FAILED'):
        # A published run cannot still have pages. A failed run needs an end time.
        BlingBankRun.objects.filter(pk=run.pk).update(status=status, finished_at=now if status == 'DONE' else None)
        try:
            prepare_copy()
        except UnfinishedComparison:
            pass
        else:
            raise RuntimeError('Preparação aceita em estado incompatível.')
        if not (BlingConnection.objects.filter(tokens='synthetic', expires_at=now).exists()
                and BlingBankStaging.objects.count() == BlingComparisonCache.objects.count() == 1):
            raise RuntimeError('A tentativa bloqueada alterou a cópia.')
    BlingBankRun.objects.filter(pk=run.pk).update(finished_at=now)
    if prepare_copy() != (1, 1, 1) or prepare_copy() != (0, 0, 0):
        raise RuntimeError('Preparação incompleta ou não idempotente.')
    if not BlingConnection.objects.filter(pk=1, issuer=identity.issuer, last_request_at=now,
                                          last_sync_at=now, tokens='', expires_at=None).exists():
        raise RuntimeError('Identidade histórica ou desconexão inválida.')


def verify_upgrade():
    from apps.integrations.models import (
        BlingConnection, BlingBankDay, BlingBankRun, BlingBankStaging, BlingComparisonCache,
    )
    from bling_copy import IncompatibleSchema, prepare_copy
    try:
        prepare_copy()
    except IncompatibleSchema:
        pass
    else:
        raise RuntimeError('Preparação indevida no destino multiempresa.')
    if (not BlingConnection.objects.filter(pk=1, company_id=1, issuer='12345678000195',
                                           tokens='', expires_at=None).exists()
            or BlingConnection.objects.filter(company_id=2).exists()
            or BlingBankStaging.objects.exists() or BlingComparisonCache.objects.exists()
            or not BlingBankRun.objects.filter(status='FAILED', link__external__connection_id=1).exists()
            or not BlingBankDay.objects.filter(link__external__connection_id=1, link__automatic=False).exists()):
        raise RuntimeError('Falha na segregação ou preservação do histórico Bling.')
    print('Bling sem credenciais, cache ou páginas parciais. Histórico bancário preservado.')
