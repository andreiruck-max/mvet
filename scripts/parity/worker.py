"""Periodic reader restricted to pre-provisioned synthetic PostgreSQL databases."""
import re

import psycopg
from django.db import transaction

from apps.core.models import Transition
from apps.core.transition import TransitionFailure, process_request
from .tax_feed import guard, process_tax_request


def cycle(database, slot, *, full=True):
    """Run one batch and acknowledge after commit while the source is still open."""
    if not (re.fullmatch(r'test_mvet_cdc_[a-f0-9]{32}', database)
            and re.fullmatch(r'lab_[a-f0-9]{32}', slot)):
        raise ValueError('Disposable database and slot required')
    source = None
    try:
        with transaction.atomic(durable=True):
            guard()
            state = Transition.objects.select_for_update(skip_locked=True).filter(pk=1).first()
            if state and state.closed_at:
                return 'closed'
            if not state or state.command == 'finish':
                return 'paused'
            if state.source_database != database or not state.checkpoint:
                raise RuntimeError('Snapshot mismatch')
            if state.failed and state.command != 'retry':
                return 'paused'
            if not state.command:
                state.command = 'refresh'
                state.save(update_fields=['command'])

            def fail(reason):
                def reject(position):
                    raise TransitionFailure(reason, position)
                process_request(reject)
                return 'failed'

            try:
                source = psycopg.connect(host='127.0.0.1', dbname=database, autocommit=True,
                                         connect_timeout=5, options='-c statement_timeout=60000')
                slot_ok = source.execute("""SELECT 1 FROM pg_replication_slots
                    WHERE database=current_database() AND slot_name=%s AND plugin='pgoutput'
                      AND NOT active AND confirmed_flush_lsn<=%s::pg_lsn""",
                    (slot, state.checkpoint)).fetchone()
                if not slot_ok:
                    return fail('conflict')
                ok = process_tax_request(source, slot, channels=full, catalog=full, ledger=full, sales=full)
            except psycopg.OperationalError:
                return fail('connection')
            if not ok:
                return 'failed'
            state.refresh_from_db(fields=['pending'])
            return 'draining' if state.pending else 'idle'
    except psycopg.OperationalError:
        # A lost acknowledgement cannot roll back an already committed destination.
        # The next cycle re-reads the slot and skips positions through the checkpoint.
        return 'reconnect'
    finally:
        if source is not None:
            source.close()


def run(database, slot, stop, *, interval=5, full=True):
    """Poll until signalled. A business conflict requires a panel retry."""
    if interval <= 0:
        raise ValueError('Positive interval required')
    while not stop.is_set():
        result = cycle(database, slot, full=full)
        if result == 'closed':
            return result
        if stop.wait(0.1 if result == 'draining' else interval):
            break
    return 'stopped'
