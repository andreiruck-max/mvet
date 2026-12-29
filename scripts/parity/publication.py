"""Read only catalog metadata before opening a synthetic replication batch."""
from apps.core.transition import TransitionFailure

EXCLUDED = frozenset({
    'integrations_blingconnection',
    'integrations_blingbankstaging',
    'integrations_blingcomparisoncache',
})


def check_publication(source, expected, position):
    if source.info.host != '127.0.0.1' or not source.info.dbname.startswith('test_mvet_cdc_'):
        raise RuntimeError('Disposable source required')
    tables = source.execute("""
        SELECT t.schemaname, t.tablename, t.attnames::text[], t.rowfilter IS NULL,
               c.relreplident='f', p.pubinsert AND p.pubupdate AND p.pubdelete AND NOT p.puballtables
        FROM pg_publication_tables t
        JOIN pg_publication p ON p.pubname=t.pubname
        JOIN pg_namespace n ON n.nspname=t.schemaname
        JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=t.tablename
        WHERE t.pubname='lab_pub'""").fetchall()
    if len(tables) != len(expected) or {row[1] for row in tables} != set(expected):
        raise TransitionFailure('schema', position)
    for schema, table, columns, unfiltered, full, complete in tables:
        if (schema != 'public' or table in EXCLUDED or not (unfiltered and full and complete)
                or sorted(columns) != sorted(expected[table])):
            raise TransitionFailure('schema', position)
