"""One-time handling of non-streamed tables on the disposable pre-upgrade copy."""
import os

from django.db import connection, transaction

# Keep the source column inventory even for tables forbidden in the publication.
COPY_ONLY = {
    'integrations_blingconnection': ('id', 'issuer', 'expires_at', 'last_request_at', 'last_sync_at', 'tokens'),
    'integrations_blingcomparisoncache': ('id', 'actor_id', 'payload'),
    'integrations_blingbankstaging': ('id', 'external_id', 'data', 'run_id'),
}


class IncompatibleSchema(RuntimeError):
    pass


class UnfinishedComparison(RuntimeError):
    pass


def prepare_copy():
    """No remote connection, no credentials returned, no multi-company writes."""
    if (os.environ.get('BLING_NETWORK_ENABLED') != '0'
            or connection.vendor != 'postgresql'
            or connection.settings_dict['HOST'] not in ('127.0.0.1', 'localhost')
            or connection.settings_dict['NAME'] != 'test_mvet_history'):
        raise RuntimeError('Exige a cópia descartável com rede Bling bloqueada.')
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('SELECT current_database()')
        if cur.fetchone()[0] != 'test_mvet_history':
            raise RuntimeError('Banco de ensaio inválido.')
        cur.execute("""LOCK TABLE public.integrations_blingbankrun,
            public.integrations_blingbankstaging, public.integrations_blingcomparisoncache,
            public.integrations_blingconnection IN SHARE ROW EXCLUSIVE MODE NOWAIT""")
        for table, expected in COPY_ONLY.items():
            cur.execute("""SELECT attname FROM pg_attribute WHERE attrelid=%s::regclass
                AND attnum>0 AND NOT attisdropped""", ['public.' + table])
            if sorted(name for name, in cur.fetchall()) != sorted(expected):
                raise IncompatibleSchema('Somente esquema da cópia histórica anterior ao multiempresa.')
        cur.execute("""SELECT EXISTS (SELECT 1 FROM public.integrations_blingbankrun
            WHERE status NOT IN ('DONE','FAILED') OR finished_at IS NULL)
            OR EXISTS (SELECT 1 FROM public.integrations_blingbankstaging s
                LEFT JOIN public.integrations_blingbankrun r ON r.id=s.run_id
                WHERE r.status IS DISTINCT FROM 'FAILED')""")
        if cur.fetchone()[0]:
            raise UnfinishedComparison('Consulta bancária incompleta ou dados temporários inconsistentes.')
        cur.execute("""UPDATE public.integrations_blingconnection SET tokens='', expires_at=NULL
            WHERE tokens<>'' OR expires_at IS NOT NULL""")
        cleared = cur.rowcount
        cur.execute('DELETE FROM public.integrations_blingcomparisoncache')
        cache = cur.rowcount
        cur.execute('DELETE FROM public.integrations_blingbankstaging')
        return cleared, cache, cur.rowcount
