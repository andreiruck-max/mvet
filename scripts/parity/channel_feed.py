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
            CREATE TABLE lab_identity (
                source_db text NOT NULL, source_user bigint NOT NULL, source_payee bigint NOT NULL,
                destination_user bigint NOT NULL UNIQUE REFERENCES auth_user(id),
                PRIMARY KEY(source_db,source_user), UNIQUE(source_db,source_payee));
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


def eligible_user(user_id, position):
    from django.contrib.auth import get_user_model
    from apps.accounts.models import UserCompanyAccess
    from apps.accounts.company_access import has_company_permission

    user = get_user_model().objects.select_for_update().filter(
        pk=user_id, is_active=True, is_superuser=False).first()
    if not user or not UserCompanyAccess.objects.select_for_update().filter(
            user=user, company_id=1, active=True).first() or not has_company_permission(
            user, 1, 'core.view_own_commissions'):
        raise TransitionFailure('conflict', position, 1)
    return user


def approve_identity(actor, source_db, source_user, source_payee, destination_user):
    from django.core.exceptions import PermissionDenied
    from apps.core.services import audit
    from apps.commissions.models import Payee
    from .tax_feed import guard

    guard()
    if not actor.is_active or not actor.is_superuser or not source_db.startswith('test_mvet_cdc_'):
        raise PermissionDenied
    user = eligible_user(destination_user, '0/0')
    if Payee.objects.filter(user=user).exists():
        raise TransitionFailure('conflict', '0/0', 1)
    with connection.cursor() as cur:
        cur.execute('INSERT INTO lab_identity VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                    (source_db, source_user, source_payee, user.pk))
        if not cur.rowcount:
            raise TransitionFailure('conflict', '0/0', 1)
    audit(actor, user, 'cdc_identity', after={'source': source_db, 'user': source_user, 'payee': source_payee})


def translate(table, row, position, source_db, *, previous=False):
    from .tax_feed import guard

    guard()
    if table != PAYEE or not row or row[-1] is None:
        return row
    with connection.cursor() as cur:
        cur.execute("""SELECT destination_user FROM lab_identity
                       WHERE source_db=%s AND source_user=%s AND source_payee=%s FOR UPDATE""",
                    (source_db, row[-1], row[0]))
        match = cur.fetchone()
    if not match:
        raise TransitionFailure('conflict', position, 1)
    # Removing a link must remain possible after access was revoked.
    if not previous:
        eligible_user(match[0], position)
    value = str(match[0]) if isinstance(row[-1], str) else match[0]
    return type(row)([*row[:-1], value])


def apply_channel(table, old, new, position, *, source_db=None):
    from .tax_feed import guard
    guard()
    old = translate(table, old, position, source_db, previous=True)
    new = translate(table, new, position, source_db)
    columns = TABLES[table]
    fields = ','.join(columns)
    key = (new or old)[0]
    with connection.cursor() as cur:
        if table == CHANNEL and new and new[-1] is not None:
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
        if table == PAYEE and (not new or (old[-1] is not None and new[-1] is None)):
            cur.execute('DELETE FROM lab_identity WHERE source_db=%s AND source_payee=%s', (source_db, key))
        cur.execute("SET LOCAL mvet.lab_apply='off'")
        return 'updated' if new else 'deleted'
