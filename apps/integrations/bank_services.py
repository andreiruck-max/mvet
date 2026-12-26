"""Read-only Bling statement mirror. No writes to either financial ledger."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.db.models import Count, Sum
from django.utils import timezone
from apps.accounts.access import master
from apps.core.services import audit, require
from apps.finance.models import FinancialAccount, FinancialEntry
from . import bling
from .models import (BlingConnection, BlingBankAccount, BlingBankLink, BlingBankRun,
                     BlingBankStaging, BlingBankEntry, BlingBankDay)

LOCK_ID = 7319057
ZERO = Decimal('0.00')
ACTIVE = ['QUEUED', 'RUNNING']


def owner(actor):
    company_id = bling.connection_owner(actor)
    if company_id == 2:
        from apps.sales.tax_access import require_agro_configuration
        require_agro_configuration(actor, 'core.view_finance', 'core.fetch_bling')
    return company_id


def access(actor):
    owner(actor)
    require(actor, 'core.view_finance')
    require(actor, 'core.fetch_bling')


def identifier(value):
    value = str(value)
    if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 10**40:
        raise ValidationError('Identificador financeiro inválido recebido do Bling.')
    return str(int(value))


def rows(response):
    result = response.get('data') if isinstance(response, dict) else None
    if not isinstance(result, list) or len(result) > 1000:
        raise ValidationError('Lista financeira inválida recebida do Bling.')
    return result


def fetch_accounts(*, actor, page):
    master(actor)
    if not 1 <= page <= 1000:
        raise ValidationError('Página inválida.')
    conn = BlingConnection.objects.filter(company_id=owner(actor)).first()
    if not conn or not conn.tokens:
        raise ValidationError('Conecte o Bling antes de consultar as contas.')
    data = rows(bling.read('/contas-contabeis?' + urlencode(dict(pagina=page, limite=100,
        ocultarInvisiveis='false', ocultarTipoContaBancaria='false')), company_id=conn.company_id))
    normalized = []
    for row in data:
        if not isinstance(row, dict) or not isinstance(row.get('descricao'), str):
            raise ValidationError('Conta financeira inválida recebida do Bling.')
        normalized.append((identifier(row.get('id')), row['descricao'][:240]))
    with transaction.atomic():
        for external_id, description in normalized:
            BlingBankAccount.objects.update_or_create(connection=conn, external_id=external_id,
                defaults={'description': description})
    return bool(data)


@transaction.atomic
def configure(*, actor, account_id, external, start_date, opening_balance, automatic):
    master(actor)
    company_id = owner(actor)
    if external.connection.company_id != company_id:
        raise ValidationError('A conta Bling pertence a outra empresa.')
    account = FinancialAccount.objects.select_for_update().get(company_id=company_id, pk=account_id)
    if start_date < account.opening_date or start_date > timezone.localdate():
        raise ValidationError('A data inicial deve estar entre a abertura da conta MVet e hoje.')
    obj = BlingBankLink.objects.select_for_update().filter(account=account).first()
    if obj and obj.external_id != external.pk:
        raise ValidationError('O vínculo com o Bling não pode ser trocado: o histórico importado pertence à conta original.')
    if BlingBankLink.objects.filter(external=external).exclude(account=account).exists():
        raise ValidationError('Esta conta Bling já está vinculada a outra conta MVet.')
    before = {} if obj is None else {'start_date': str(obj.start_date), 'opening_balance': str(obj.opening_balance), 'automatic': obj.automatic}
    if obj is None:
        obj = BlingBankLink(account=account, external=external)
    obj.start_date, obj.opening_balance, obj.automatic, obj.actor = start_date, opening_balance, automatic, actor
    obj.full_clean(); obj.save()
    audit(actor, obj, 'bling_bank_configured', before=before, after={
        'external': external.external_id, 'start_date': str(start_date),
        'opening_balance': str(opening_balance), 'automatic': automatic})
    return obj


def first_missing_day(link, through):
    expected = link.start_date
    for day in link.days.filter(date__range=(expected, through)).order_by('date').values_list('date', flat=True):
        if day != expected:
            break
        expected += timedelta(days=1)
    return expected if expected <= through else None


@transaction.atomic
def enqueue(*, actor, link_id, start=None, end=None, automatic=False, on_open=False):
    access(actor)
    company_id = bling.connection_owner(actor)
    obj = BlingBankLink.objects.select_for_update().get(
        pk=link_id, account__company_id=company_id, external__connection__company_id=company_id)
    if automatic and not obj.automatic and not on_open:
        return None
    today = timezone.localdate()
    if automatic:
        obj.requested_through = today
        obj.save(update_fields=['requested_through'])
    # Reuse a pending request when several tabs/users open the same account.
    active = obj.runs.filter(status__in=ACTIVE).first()
    if active:
        if not automatic and (start is None or end is None or start < active.start or end > active.end):
            raise ValidationError('Já existe uma consulta em andamento para outro período. Aguarde sua conclusão e atualize o período desejado.')
        return active
    today = timezone.localdate()
    if automatic:
        # Also fill days without visits, but never repeatedly download all history.
        missing = first_missing_day(obj, today)
        start = max(obj.start_date, missing - timedelta(days=1)) if missing else today
        end = min(today, start + timedelta(days=365))
    if start is None or end is None or start > end or end > today or start < obj.account.opening_date or (end-start).days > 365:
        raise ValidationError('Escolha até 366 dias, entre a abertura da conta MVet e hoje.')
    run = BlingBankRun.objects.create(link=obj, actor=actor, start=start, end=end)
    audit(actor, run, 'bling_bank_requested', after={'start': str(start), 'end': str(end), 'automatic': automatic})
    return run


def parse_entry(row, run):
    """Normalize API scalars, retaining strict account/range/precision checks."""
    field = 'estrutura'
    try:
        field = 'id'; ext = identifier(row['id'])
        field = 'contaFinanceira.id'
        if identifier(row['contaFinanceira']['id']) != run.link.external.external_id:
            raise ValueError
        field = 'data'
        raw_date = row['data']
        # Some financial responses contain an ISO time suffix. Preserve calendar
        # date supplied by Bling rather than converting it through UTC.
        from datetime import datetime
        if not isinstance(raw_date,str):raise ValueError
        if len(raw_date)>10:
            datetime.fromisoformat(raw_date.replace('Z','+00:00'))
        day = date.fromisoformat(raw_date[:10])
        if not run.start <= day <= run.end:raise ValueError
        field = 'debCred'; direction = row['debCred']
        if direction not in ('D','C'):raise ValueError
        field = 'situacao'; state = row['situacao']
        # Bling may return an empty situation even when a situation filter is
        # supplied. For an empty value, use only the explicitly requested phase;
        # reject any conflicting non-empty value to avoid incorrect balances.
        if state not in ('', run.phase): raise ValueError
        field = 'valor'; raw_value=row['valor']
        if isinstance(raw_value,bool):raise ValueError
        value = Decimal(str(raw_value))
        # Debit values can already carry a minus sign; debCred is authoritative.
        if not value.is_finite() or abs(value) >= 10**16:raise ValueError
        rounded=value.quantize(Decimal('.01'))
        if value != rounded:
            if not isinstance(raw_value,float) or abs(value-rounded)>Decimal('0.000000001'):raise ValueError
            value=rounded
        value = -abs(value) if direction == 'D' else abs(value)
        def text(value, limit):
            if value is None: return ''
            if not isinstance(value, str): raise ValueError
            return value[:limit]
        field = 'origem'; origin = row.get('origem') or {}
        source_type=text(origin.get('tipo'),80)
        field = 'descricao'; description=text(row.get('descricao'),1000)
        field = 'observacoes'; notes=text(row.get('observacoes'),10000)
        field = 'contato.nome'; counterparty=text((row.get('contato') or {}).get('nome'),240)
        return ext, dict(date=str(day), amount=str(value), deleted=run.phase == 'E',
            description=description, notes=notes, counterparty=counterparty,
            source_type=source_type, source_id=str(origin.get('id') or '')[:40])
    except (KeyError, TypeError, ValueError, InvalidOperation, AttributeError, ValidationError):
        # Report only field and page, never raw financial data or credentials.
        raise ValidationError(f'Lançamento Bling inválido: campo {field}, página {run.page}, situação {run.phase}. Conta, período e precisão precisam corresponder à consulta. O extrato anterior foi preservado.') from None


INTERVAL = timedelta(hours=1)
BACKOFF = 'Limite do Bling atingido'


def links_for(actor):
    return BlingBankLink.objects.filter(account__company_id=bling.connection_owner(actor),
                                        external__connection__company_id=bling.connection_owner(actor))


@transaction.atomic
def request_current(link_id, actor=None, *, force=False):
    """Serialize the due check with enqueue, including simultaneous worker and browser requests."""
    link = BlingBankLink.objects.select_for_update(of=('self',)).select_related(
        'actor', 'external__connection', 'account').get(pk=link_id)
    if actor is None:
        actor = worker_actor(BlingBankRun(link=link, actor=link.actor))
    if link.account.company_id != owner(actor) or link.external.connection.company_id != link.account.company_id:
        raise PermissionDenied
    access(actor)
    now = timezone.now()
    today = timezone.localdate(now)
    last = link.runs.order_by('-pk').first()
    if last and last.status in ACTIVE:
        if last.end < today and link.requested_through != today:
            link.requested_through = today
            link.save(update_fields=['requested_through'])
        return False
    if last and last.status == 'FAILED' and not force and (last.finished_at or last.created_at) > now - INTERVAL:
        return False
    if last and last.status == 'DONE' and not first_missing_day(link, today):
        freshness = timedelta(seconds=60) if force else INTERVAL
        if link.days.filter(date=today, checked_at__date=today, checked_at__gt=now-freshness).exists():
            return False
    enqueue(actor=actor, link_id=link.pk, automatic=True, on_open=True)
    return True


def refresh_accounts(actor=None):
    """The opening preference is independent of the hourly schedule."""
    if actor is not None:
        access(actor)
    links = links_for(actor) if actor is not None else BlingBankLink.objects.all()
    # Start large wallets first. The page queue rotates by next_attempt, so smaller banks also progress.
    batch = links.annotate(volume=Count('entries')).values_list(
        'pk', 'account__kind', 'external__description', 'account__name', 'volume')
    def priority(item):
        pk, kind, external, name, volume = item
        names = [''.join(c for c in v.lower() if c.isalnum()) for v in (external, name)]
        mp = any('mercadopago' in v or v == 'mpago' for v in names)
        return (not mp, -volume, kind != 'WALLET', pk)
    queued = 0
    for pk, *_ in sorted(batch, key=priority):
        try:
            queued += request_current(pk, actor, force=actor is not None)
        except PermissionDenied:
            if actor is not None:
                raise
            # Revoked permissions on one connection cannot starve other accounts.
            continue
    return queued


def tick():
    with connection.cursor() as db:
        db.execute('SELECT pg_try_advisory_lock(%s)', [LOCK_ID])
        locked = db.fetchone()[0]
    if not locked: return False
    try:
        now = timezone.now()
        paused = BlingBankRun.objects.filter(message__startswith=BACKOFF, next_attempt__gt=now).values('link__external__connection_id')
        run = BlingBankRun.objects.filter(status__in=ACTIVE, next_attempt__lte=now).exclude(
            link__external__connection_id__in=paused).select_related(
            'actor', 'link__external', 'link__account').order_by('next_attempt','pk').first()
        if not run: return False
        process_page(run)
        return True
    finally:
        with connection.cursor() as db:
            db.execute('SELECT pg_advisory_unlock(%s)', [LOCK_ID])


def worker_actor(run):
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from apps.accounts.company_context import resolve_scope
    company_id = run.link.account.company_id
    if company_id != run.link.external.connection.company_id:
        raise PermissionDenied
    actor = get_user_model().objects.get(pk=run.actor_id)
    if getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        actor._mvet_company_scope = resolve_scope(actor, company_id)
    elif company_id != 1:
        raise PermissionDenied
    access(actor)
    return actor


def process_page(run):
    if run.status not in ACTIVE: return
    try:
        actor = worker_actor(run)
        BlingBankRun.objects.filter(pk=run.pk).update(status='RUNNING')
        data = rows(bling.read('/caixas?' + urlencode(dict(pagina=run.page, dataInicial=run.start.isoformat(),
            dataFinal=run.end.isoformat(), idContaFinanceira=run.link.external.external_id,
            situacaoConciliacao=3, situacao=run.phase)), company_id=bling.connection_owner(actor)))
        parsed = [parse_entry(row, run) for row in data]
        if len(set(ext for ext, _ in parsed)) != len(parsed):
            raise ValidationError('O Bling repetiu movimentos na página. Reconsulte o período.')
        with transaction.atomic():
            locked = BlingBankRun.objects.select_for_update().get(pk=run.pk)
            if locked.page != run.page or locked.phase != run.phase or locked.status not in ACTIVE:
                return
            page = dict(parsed)
            prior = run.staged.filter(external_id__in=page).values_list('external_id', 'data')
            for ext, stored in prior:
                if stored['deleted'] != page[ext]['deleted']:
                    raise ValidationError('O Bling retornou o mesmo lançamento como registrado e excluído. Importação interrompida para proteger o saldo.')
                raise ValidationError('O Bling repetiu uma página. Reconsulte o período.')
            BlingBankStaging.objects.bulk_create([
                BlingBankStaging(run=run, external_id=ext, data=values) for ext, values in parsed])
            if parsed:
                if run.page >= 10000: raise ValidationError('Limite de páginas atingido. Reduza o período.')
                locked.page += 1
            elif run.phase == 'R':
                locked.phase, locked.page = 'E', 1
            else:
                publish(locked)
                return
            locked.attempts = 0
            locked.message = f'Atualizando extrato: página {locked.page} ({"movimentos" if locked.phase == "R" else "excluídos"}).'
            locked.next_attempt = timezone.now() + timedelta(seconds=1)
            locked.save()
    except PermissionDenied:
        BlingBankRun.objects.filter(pk=run.pk).update(status='FAILED', finished_at=timezone.now(),
            message='Consulta interrompida: usuário sem permissão financeira/Bling. Histórico salvo preservado.')
    except ValidationError as exc:
        attempts = run.attempts + 1
        delay = max(300, getattr(exc, 'retry_seconds', 0))
        retry_at = timezone.now() + timedelta(seconds=delay)
        note = f' Nova tentativa em {timezone.localtime(retry_at):%d/%m/%Y às %H:%M}.' if attempts < 3 else ' Use Atualizar para tentar novamente.'
        BlingBankRun.objects.filter(pk=run.pk).update(attempts=attempts,
            status='FAILED' if attempts >= 3 else 'QUEUED', finished_at=timezone.now() if attempts >= 3 else None,
            next_attempt=retry_at, message=('; '.join(exc.messages) + note)[:500])


@transaction.atomic
def publish(run):
    # Publish only after both full paginations. A failed/partial fetch cannot erase the saved statement.
    link = BlingBankLink.objects.select_for_update().get(pk=run.link_id)
    actor = worker_actor(run)
    now = timezone.now()
    BlingBankEntry.objects.filter(link=link, date__range=(run.start,run.end)).update(present=False)
    batch = []
    def save_entries():
        BlingBankEntry.objects.bulk_create(batch, update_conflicts=True,
            unique_fields=['link','external_id'], update_fields=['date','amount','description','notes',
                'counterparty','source_type','source_id','deleted','present','checked_at'])
        batch.clear()
    for row in run.staged.iterator(chunk_size=500):
        batch.append(BlingBankEntry(link=link, external_id=row.external_id, **row.data, present=True, checked_at=now))
        if len(batch) == 500:
            save_entries()
    if batch:
        save_entries()
    BlingBankDay.objects.bulk_create([
        BlingBankDay(link=link,date=run.start+timedelta(days=i),checked_at=now)
        for i in range((run.end-run.start).days+1)], update_conflicts=True,
        unique_fields=['link','date'], update_fields=['checked_at'])
    run.status, run.finished_at, run.message = 'DONE', now, 'Extrato atualizado e salvo.'
    run.save()
    run.staged.all().delete()  # Transient page buffer only; published history is retained.
    audit(run.actor, run, 'bling_bank_imported', after={'start':str(run.start),'end':str(run.end)})
    if link.requested_through:
        if run.end < link.requested_through or first_missing_day(link, link.requested_through):
            enqueue(actor=actor, link_id=link.pk, automatic=True, on_open=True)
        else:
            link.requested_through = None
            link.save(update_fields=['requested_through'])


def comparison(link, start, end):
    """Net flows, not one-to-one transaction matching. Unknown coverage is never zero."""
    end = min(end, timezone.localdate())
    start = max(start, link.account.opening_date)
    if start > end: return None
    local = FinancialEntry.objects.filter(company_id=link.account.company_id, account=link.account, operation__status='POSTED', operation__date__lte=end)
    external = link.entries.filter(present=True, deleted=False)
    covered = set(link.days.filter(date__range=(min(start,link.start_date),end)).values_list('date',flat=True))
    local_daily = {r['operation__date']:r['net'] for r in local.filter(operation__date__gte=start).values('operation__date').annotate(net=Sum('amount'))}
    remote_daily = {r['date']:r['net'] for r in external.filter(date__range=(start,end)).values('date').annotate(net=Sum('amount'))}
    days = [start+timedelta(days=i) for i in range((end-start).days+1)]
    period_complete = all(day in covered for day in days)
    local_net = sum(local_daily.values(),ZERO)
    remote_net = sum(remote_daily.values(),ZERO) if period_complete else None
    missing = next((day for day in (link.start_date+timedelta(days=i)
                    for i in range((end-link.start_date).days+1)) if day not in covered), None)
    balance_complete = end >= link.start_date and missing is None
    remote_balance = None
    if balance_complete and link.opening_balance is not None:
        remote_balance = link.opening_balance + (external.filter(date__range=(link.start_date,end)).aggregate(v=Sum('amount'))['v'] or ZERO)
    local_balance = link.account.opening_balance + (local.aggregate(v=Sum('amount'))['v'] or ZERO)
    carried_difference = None
    if remote_balance is not None and remote_net is not None and start >= link.start_date:
        carried_difference = (local_balance - remote_balance) - (local_net - remote_net)
    return dict(start=start,end=end,missing_day=missing,carried_difference=carried_difference,local_balance=local_balance,remote_balance=remote_balance,
        balance_difference=local_balance-remote_balance if remote_balance is not None else None,
        local_net=local_net,remote_net=remote_net,net_difference=local_net-remote_net if remote_net is not None else None,
        complete=period_complete, daily=[dict(date=d, local=local_daily.get(d,ZERO),
            remote=remote_daily.get(d,ZERO) if d in covered else None,
            difference=local_daily.get(d,ZERO)-remote_daily.get(d,ZERO) if d in covered else None) for d in reversed(days)])


def balance_badge(account):
    today = timezone.localdate()
    link = BlingBankLink.objects.filter(account=account).select_related('account', 'actor', 'external').first()
    if not link:
        return dict(symbol='—', label='Sem vínculo Bling', css='', state='unlinked')
    run = link.runs.order_by('-pk').first()
    last = link.runs.filter(status='DONE').order_by('-finished_at').first()
    checked = last.finished_at if last else None

    def badge(state, symbol, message, difference=None):
        stamp = timezone.localtime(checked).strftime('%d/%m/%Y %H:%M') if checked else 'nenhuma'
        return dict(state=state, symbol=symbol, css='bank-' + state, checked=checked,
                    label=f'{message} · Última consulta concluída: {stamp}', message=message,
                    difference=difference, busy=bool(run and run.status in ACTIVE))

    if run and (run.status == 'FAILED' or run.status in ACTIVE and run.attempts):
        return badge('failure', '!', run.message or 'Falha na consulta ao Bling')
    if run and run.status in ACTIVE:
        paused = BlingBankRun.objects.filter(link__external__connection_id=link.external.connection_id,
            message__startswith=BACKOFF, next_attempt__gt=timezone.now()).order_by('-next_attempt').first()
        if paused:
            return badge('failure', '!', f'Limite do Bling · fila pausada até {timezone.localtime(paused.next_attempt):%d/%m/%Y %H:%M}')
        return badge('busy', '◷', run.message or 'Atualização na fila')
    try:
        worker_actor(BlingBankRun(link=link, actor=link.actor))
    except PermissionDenied:
        return badge('failure', '!', 'Responsável pelo vínculo sem acesso. Salve o vínculo com um administrador autorizado.')
    if link.opening_balance is None:
        return badge('incomplete', '?', 'Informe o saldo do Bling anterior aos movimentos da data inicial.')
    missing = first_missing_day(link, today)
    end = today
    if missing:
        if missing != today or today <= link.start_date or not last:
            return badge('incomplete', '…', f'Histórico incompleto · falta consultar {missing:%d/%m/%Y}')
        end = today - timedelta(days=1)
    day = link.days.filter(date=end).first()
    if not day or not last:
        return badge('incomplete', '…', 'Histórico incompleto · aguardando a primeira consulta')
    stale = end != today or timezone.localdate(day.checked_at) != today or day.checked_at <= timezone.now()-INTERVAL
    difference = comparison(link, end, end)['balance_difference']
    if difference is None:
        return badge('incomplete', '…', 'Histórico incompleto · confira a data inicial')
    if difference:
        amount = format(difference, '.2f').replace('.', ',')
        suffix = f' · consulta anterior até {end:%d/%m/%Y}' if stale else ''
        return badge('mismatch', '≠', f'Diferença MVet menos Bling: R$ {amount}{suffix}', difference)
    if stale:
        return badge('stale', '≈', f'Saldo igual em consulta anterior · até {end:%d/%m/%Y}. Aguarde nova consulta.', ZERO)
    return badge('match', '✓', 'Saldo conferido · a igualdade não valida cada lançamento.', ZERO)
