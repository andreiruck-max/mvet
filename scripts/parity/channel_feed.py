"""Explicit 2.0 contracts for the disposable multi-table CDC rehearsal."""
from django.db import connection
from apps.core.transition import TransitionFailure

PAYEE = 'commissions_payee'
CHANNEL = 'sales_saleschannel'
TABLES = {
    PAYEE: ('id', 'name', 'kind', 'default_rate', 'active', 'user_id'),
    CHANNEL: ('id', 'name', 'active', 'commission_payee_id'),
}


def prepare_channels():
    from .tax_feed import guard
    guard()
    with connection.cursor() as cur:
        cur.execute("""
            CREATE TABLE lab_imported (relation text, id bigint, PRIMARY KEY(relation,id));
            CREATE FUNCTION lab_channel_guard() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF current_setting('mvet.lab_apply',true) IS DISTINCT FROM 'on'
                   AND EXISTS (SELECT FROM lab_imported WHERE relation=TG_TABLE_NAME AND id=OLD.id) THEN
                    RAISE EXCEPTION 'Registro sincronizado' USING ERRCODE='23514';
                END IF;
                IF TG_OP='DELETE' THEN RETURN OLD; END IF;
                RETURN NEW;
            END $$;
        """)
        for table in TABLES:
            cur.execute(f"""CREATE TRIGGER lab_channel_lock BEFORE UPDATE OR DELETE ON {table}
                            FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")


def apply_channel(table, old, new, position):
    from .tax_feed import guard
    guard()
    columns = TABLES[table]
    fields = ','.join(columns)
    key = (new or old)[0]
    with connection.cursor() as cur:
        if new and new[-1] is not None:
            # Access identities must never be inferred from matching user IDs.
            if table == PAYEE:
                raise TransitionFailure('conflict', position, 1)
            cur.execute("""SELECT 1 FROM lab_imported i JOIN commissions_payee p ON p.id=i.id
                           WHERE i.relation=%s AND i.id=%s AND p.company_id=1""", (PAYEE, new[-1]))
            if not cur.fetchone():
                raise TransitionFailure('conflict', position, 1)
        if old is None:
            params = ','.join(['%s'] * len(columns))
            cur.execute(f"""INSERT INTO {table}({fields},company_id) VALUES({params},1)
                            ON CONFLICT DO NOTHING""", new)
            if not cur.rowcount:
                raise TransitionFailure('conflict', position, 1)
            cur.execute('INSERT INTO lab_imported VALUES(%s,%s)', (table, key))
            cur.execute(f"""SELECT setval(pg_get_serial_sequence(%s,'id'),
                greatest((SELECT max(id) FROM {table}),nextval(pg_get_serial_sequence(%s,'id'))))""",
                        (table, table))
            return 'inserted'
        cur.execute(f"""SELECT {','.join('t.' + c + '::text' for c in columns)}
                        FROM {table} t JOIN lab_imported i ON t.id=i.id
                        WHERE i.relation=%s AND t.id=%s AND t.company_id=1 FOR UPDATE""", (table, key))
        row = cur.fetchone()
        if not row or old[0] != key:
            raise TransitionFailure('conflict', position, 1)
        values = list(row)
        values[columns.index('active')] = 't' if values[columns.index('active')] == 'true' else 'f'
        if values != old:
            raise TransitionFailure('conflict', position, 1)
        cur.execute("SET LOCAL mvet.lab_apply='on'")
        if new:
            assignments = ','.join(f'{field}=%s' for field in columns[1:])
            cur.execute(f'UPDATE {table} SET {assignments} WHERE company_id=1 AND id=%s', [*new[1:], key])
        else:
            cur.execute(f'DELETE FROM {table} WHERE company_id=1 AND id=%s', (key,))
            cur.execute('DELETE FROM lab_imported WHERE relation=%s AND id=%s', (table, key))
        cur.execute("SET LOCAL mvet.lab_apply='off'")
        return 'updated' if new else 'deleted'
