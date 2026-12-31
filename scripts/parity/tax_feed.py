"""PostgreSQL laboratory adapter. No production provisioning or source writes."""
import os

from django.db import connection, IntegrityError, ProgrammingError

from apps.core.transition import TransitionFailure
from .cdc_lab import transactions
from .publication import check_publication
from .crm_feed import BATCH, owner_column
from .audit_feed import AUDIT, verify_audit, reserve_ids
from .commission_feed import LINK
from .purchase_feed import SUPPLIER
from .sales_feed import SALES, SNAPSHOT, destination, apply_event, mapped, verify_sales
from .ledger_feed import LEDGER, OP, append, translated, verify_ledger, verify_sale_costs, verify_item_costs
from .catalog_feed import CATALOG, POLICY, PRODUCT, BALANCE, apply_catalog, reconcile_balances
from .channel_feed import TABLES, apply_channel, translate

COLUMNS = ('id', 'name', 'rate', 'starts_on', 'ends_on', 'base', 'active')
CONTRACT = {'sales_taxrule': COLUMNS}
BATCH_SIZE = 500


def guard():
    if (os.environ.get('MVET_SYNTHETIC_CDC') != '1' or connection.settings_dict['HOST'] != '127.0.0.1'
            or not connection.settings_dict['NAME'].startswith('test_') or not connection.in_atomic_block):
        raise RuntimeError('Isolated destination transaction required')


def prepare():
    guard()
    with connection.cursor() as cur:
        cur.execute("""
            CREATE TABLE lab_tax_owner(id bigint PRIMARY KEY REFERENCES sales_taxrule(id) ON DELETE CASCADE);
            CREATE FUNCTION lab_tax_guard() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF EXISTS(SELECT FROM lab_tax_owner WHERE id=OLD.id)
                    AND current_setting('mvet.lab_apply', true) IS DISTINCT FROM 'on' THEN
                    RAISE EXCEPTION 'Registro sincronizado' USING ERRCODE='23514';
                END IF;
                IF TG_OP='DELETE' THEN RETURN OLD; END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER lab_tax_lock BEFORE UPDATE OR DELETE ON sales_taxrule
                FOR EACH ROW EXECUTE FUNCTION lab_tax_guard();
        """)


def apply(old, new, position):
    guard()
    with connection.cursor() as cur:
        if old is None:
            cur.execute("""INSERT INTO sales_taxrule(id,name,rate,starts_on,ends_on,base,active,company_id)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,1) ON CONFLICT DO NOTHING""", new)
            if not cur.rowcount:
                raise TransitionFailure('conflict', position, 1)
            cur.execute('INSERT INTO lab_tax_owner VALUES (%s)', (new[0],))
            # Preserve legacy identifiers while keeping local automatic keys above the import.
            cur.execute("""SELECT setval(pg_get_serial_sequence('sales_taxrule','id'),
                greatest((SELECT max(id) FROM sales_taxrule),nextval(pg_get_serial_sequence('sales_taxrule','id'))))""")
            return 'inserted'
        if new and new[0] != old[0]:
            raise TransitionFailure('conflict', position, 1)
        where = """ WHERE company_id=1 AND id IN (SELECT id FROM lab_tax_owner)
                    AND (id,name,rate,starts_on,ends_on,base,active)
                    IS NOT DISTINCT FROM (%s::bigint,%s::varchar,%s::numeric,%s::date,%s::date,%s::varchar,%s::boolean)"""
        cur.execute("SET LOCAL mvet.lab_apply='on'")
        if new:
            cur.execute("""UPDATE sales_taxrule SET name=%s,rate=%s,starts_on=%s,
                           ends_on=%s,base=%s,active=%s""" + where, new[1:] + old)
        else:
            cur.execute('DELETE FROM sales_taxrule' + where, old)
        if cur.rowcount != 1:
            raise TransitionFailure('conflict', position, 1)
        cur.execute("SET LOCAL mvet.lab_apply='off'")
        return 'updated' if new else 'deleted'


def consume(source, slot, checkpoint, *, observed=None, channels=False, catalog=False, ledger=False, sales=False):
    guard()
    if not source.info.dbname.startswith('test_mvet_cdc_') or source.info.host != '127.0.0.1':
        raise RuntimeError('Disposable source required')
    contracts = CONTRACT | (TABLES if channels else {}) | (CATALOG if catalog else {}) | (LEDGER if ledger else {}) | (SALES if sales else {})
    check_publication(source, contracts, checkpoint)
    counts = dict(inserted=0, updated=0, deleted=0)
    rows = source.execute("""SELECT lsn::text,data FROM pg_logical_slot_peek_binary_changes(
        %s,NULL,%s,'proto_version','1','publication_names','lab_pub')""", (slot, BATCH_SIZE))
    position = checkpoint
    try:
        with connection.cursor() as cur:
            cur.execute('LOCK TABLE sales_taxrule IN SHARE ROW EXCLUSIVE MODE')
            if channels:
                cur.execute('LOCK TABLE commissions_payee, sales_saleschannel IN SHARE ROW EXCLUSIVE MODE')
            if catalog:
                cur.execute(f"LOCK TABLE {','.join(CATALOG)}, {POLICY} IN SHARE ROW EXCLUSIVE MODE")
            if ledger:
                if not catalog:
                    raise ValueError('Ledger requires catalog')
                cur.execute(f"LOCK TABLE {','.join(LEDGER)} IN SHARE ROW EXCLUSIVE MODE")
            if sales:
                if not (ledger and channels):
                    raise ValueError('Sales require ledger and channels')
                cur.execute(f"LOCK TABLE {','.join(map(destination, SALES))} IN SHARE ROW EXCLUSIVE MODE")
            for position, events in transactions(rows, contracts):
                if observed is not None:
                    observed[:] = [position]
                cur.execute('SELECT %s::pg_lsn <= %s::pg_lsn', (position, checkpoint))
                if cur.fetchone()[0]:
                    continue
                cur.execute('SET CONSTRAINTS ALL DEFERRED')
                pending_revisions = {}
                if sales:
                    reserve_ids(cur, max((int(new[0]) for table, _, new in events
                                          if table == AUDIT and new), default=None))
                for table, old, new in events:
                    if table in SALES:
                        action = apply_event(cur, table, old, new, source.info.dbname, position, pending_revisions)
                        if action != 'unchanged':
                            counts[action] += 1
                        continue
                    if table in LEDGER:
                        counts[append(table, old, new, source.info.dbname, position)] += 1
                        continue
                    if table in CATALOG:
                        counts[apply_catalog(table, old, new, position)] += 1
                        continue
                    action = (apply_channel(table, old, new, position, source_db=source.info.dbname) if table in TABLES
                              else apply(old, new, position))
                    counts[action] += 1
                if pending_revisions:
                    raise TransitionFailure('integrity', position, len(pending_revisions))
                if catalog:
                    reconcile_balances(cur, position)
                if ledger:
                    verify_ledger(cur, position)
                if sales:
                    verify_sales(cur, position)
                try:
                    cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
                except ProgrammingError as exc:
                    if getattr(exc.__cause__, 'sqlstate', None) != 'P0001':
                        raise
                    raise TransitionFailure('integrity', position, 1) from exc
                checkpoint = position
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
            cur.execute('SET CONSTRAINTS ALL DEFERRED')
    except IntegrityError as exc:
        raise TransitionFailure('integrity', position, 1) from exc
    except ValueError as exc:
        raise TransitionFailure('schema', position) from exc
    return dict(counts, checkpoint=checkpoint, integrity=None, lag_seconds=None, pending=None)


def process_tax_request(source, slot, *, channels=False, catalog=False, ledger=False, sales=False):
    """Acknowledge only positions actually seen on this disposable slot after commit."""
    from django.db import transaction
    from apps.core.models import Transition
    from apps.core.transition import process_request

    def batch(checkpoint):
        guard()
        if (not source.autocommit or not slot.startswith('lab_')
                or not Transition.objects.filter(pk=1, source_database=source.info.dbname).exists()):
            raise RuntimeError('Source mismatch')
        observed = []
        result = consume(source, slot, checkpoint, observed=observed, channels=channels, catalog=catalog, ledger=ledger, sales=sales)
        verify_tax_rules(source, slot, result["checkpoint"], channels=channels, catalog=catalog,
                         ledger=ledger, sales=sales, metrics=result, precheck=bool(observed))
        if observed:
            position = observed[0]

            def acknowledge():
                source.execute("""SELECT pg_replication_slot_advance(slot_name, %s::pg_lsn)
                    FROM pg_replication_slots WHERE database=current_database()
                    AND slot_name=%s AND plugin='pgoutput' AND confirmed_flush_lsn < %s::pg_lsn""",
                    (position, slot, position))
            transaction.on_commit(acknowledge)
        return result

    return process_request(batch)


def queue_metrics(source, slot, checkpoint):
    """Count rows by COMMIT position, including transactions spanning a batch boundary."""
    guard()
    if (source.info.host != '127.0.0.1' or not source.info.dbname.startswith('test_mvet_cdc_')
            or not source.autocommit or not slot.startswith('lab_')):
        raise RuntimeError('Disposable source required')
    # pgoutput v1 COMMIT: tag, flags, two LSNs, then microseconds from PostgreSQL epoch.
    # Return only aggregates. Keep the source clock for both ends of the interval.
    count, oldest, now, invalid = source.execute("""
        WITH batches AS (
            SELECT xid::text,
                   count(*) FILTER (WHERE get_byte(data,0) IN (73,85,68)) AS changes,
                   min(encode(substring(data from 19 for 8),'hex'))
                       FILTER (WHERE get_byte(data,0)=67) AS stamp,
                   bool_or(get_byte(data,0) NOT IN (66,67,82,73,85,68)
                       OR (get_byte(data,0)=67 AND length(data)<>26)) AS invalid
            FROM pg_logical_slot_peek_binary_changes(
                %s,NULL,NULL,'proto_version','1','publication_names','lab_pub')
            GROUP BY xid::text
            HAVING bool_or(get_byte(data,0)=67 AND lsn>%s::pg_lsn)
        )
        SELECT coalesce(sum(changes),0)::bigint, min(stamp),
               (extract(epoch FROM clock_timestamp()-timestamptz '2000-01-01 00:00:00+00')*1000000)::bigint,
               bool_or(invalid)
        FROM batches""", (slot, checkpoint)).fetchone()
    if invalid:
        raise TransitionFailure('schema', checkpoint)
    return count, max(0, (now-int(oldest,16))//1000000) if oldest else 0


def verify_tax_rules(source, slot, checkpoint, *, channels=False, catalog=False, ledger=False, sales=False, metrics=None, precheck=True):
    """Compare the imported subset only. Never certify global ERP integrity."""
    guard()
    if (not source.autocommit or source.info.host != '127.0.0.1'
            or not source.info.dbname.startswith('test_mvet_cdc_') or not slot.startswith('lab_')):
        raise RuntimeError('Disposable source required')
    extra = (TABLES if channels else {}) | (CATALOG if catalog else {}) | (LEDGER if ledger else {}) | (SALES if sales else {})
    check_publication(source, CONTRACT | extra, checkpoint)

    def has_backlog():
        pending, lag = queue_metrics(source, slot, checkpoint)
        if metrics is not None:
            metrics.update(pending=pending, lag_seconds=lag)
        return pending > 0

    # A batch may end before the source head. Avoid loading all historical
    # rows only to discard them. Idle polls still perform the final check.
    if precheck and has_backlog():
        return None
    fields = ','.join(COLUMNS)
    expected = source.execute(f'SELECT {fields} FROM sales_taxrule ORDER BY id').fetchall()
    linked = {}
    def comparison_columns(columns):
        return ','.join(f'"{c}"::text' if c in ('payload','rules','card_order','cursor','source','approved_source','review_overrides','error_ids','cancellation_snapshot','rows','report','terms','rule_snapshot','snapshot','category_snapshot','fiscal_components','tax_snapshot','commission_installments','before','after','before_snapshot','after_snapshot') else connection.ops.quote_name(c) for c in columns)

    if extra:
        for table, columns in extra.items():
            linked[table] = source.execute(f"SELECT {comparison_columns(columns)} FROM {table} ORDER BY id").fetchall()
    if ledger:
        costs = source.execute("""SELECT stock_operation_id,cmv FROM sales_sale
                                  WHERE stock_operation_id IS NOT NULL ORDER BY stock_operation_id""").fetchall()
        items = source.execute("""SELECT s.stock_operation_id,i.id,i.quantity,i.unit_cost,i.cmv,
                   array_agg(c.movement_id ORDER BY c.id) FILTER(WHERE c.id IS NOT NULL)
            FROM sales_sale s JOIN sales_saleitem i ON i.sale_id=s.id
            LEFT JOIN sales_saleconsumption c ON c.item_id=i.id
            WHERE s.stock_operation_id IS NOT NULL GROUP BY s.stock_operation_id,i.id""").fetchall()
    # A concurrent source commit or a partial batch makes the comparison premature.
    if has_backlog():
        return None
    with connection.cursor() as cur:
        cur.execute(f"""SELECT {fields} FROM sales_taxrule
                        WHERE company_id=1 AND id IN (SELECT id FROM lab_tax_owner) ORDER BY id""")
        if cur.fetchall() != expected:
            raise TransitionFailure('integrity', checkpoint)
        for table, rows in linked.items():
            if table == AUDIT:
                verify_audit(cur, source.info.dbname, checkpoint, rows)
                continue
            rows = [translate(table, row, checkpoint, source.info.dbname) for row in rows]
            if table in SALES:
                rows = [mapped(table, row, source.info.dbname, checkpoint) for row in rows]
            if table == OP:
                rows = [translated(row, source.info.dbname, checkpoint) for row in rows]
            names = comparison_columns(extra[table])
            scope = '' if table in (SUPPLIER, LINK) or (table in CATALOG and table != BALANCE) else f'{owner_column(table)}=1 AND'
            target = destination(table)
            if table == SNAPSHOT:
                names = comparison_columns(extra[table][1:])
                cur.execute(f'''SELECT coalesce(source_id,id),{names} FROM {target}
                                WHERE company_id=1 AND legacy ORDER BY coalesce(source_id,id)''')
                if cur.fetchall() != rows:
                    raise TransitionFailure('integrity',checkpoint)
                continue
            if table == BATCH:
                cur.execute(f"SELECT {names} FROM {target} WHERE owning_company_id=1 ORDER BY id")
                if cur.fetchall() != rows:
                    raise TransitionFailure("integrity", checkpoint)
                continue
            cur.execute(f"""SELECT {names} FROM {target} WHERE {scope}
                            id IN (SELECT id FROM lab_imported WHERE relation=%s) ORDER BY id""", (target,))
            actual = cur.fetchall()
            if table == PRODUCT:
                cur.execute('SELECT id,quantity,value,average_cost FROM lab_primary')
                primary = {r[0]: r[1:] for r in cur.fetchall()}
                actual = [(*r[:7], *primary.get(r[0], ()), *r[10:]) for r in actual]
            if actual != rows:
                raise TransitionFailure('integrity', checkpoint)
        if ledger:
            from .recovery_feed import original_issues
            roots = original_issues(cur, checkpoint) if sales else {}
            costs = sorted((roots.get(op, op), cmv) for op, cmv in costs)
            items = [(roots.get(op, op), *values) for op, *values in items]
            verify_sale_costs(cur, costs, checkpoint, roots)
            verify_item_costs(cur, items, checkpoint, roots)
        if catalog:
            cur.execute(f"""SELECT product_id,minimum,markup,fixed_sale_price FROM {POLICY}
                            WHERE company_id=1 AND id IN
                            (SELECT id FROM lab_imported WHERE relation=%s) ORDER BY product_id""", (POLICY,))
            fields = ('id', 'minimum', 'markup', 'fixed_sale_price')
            if cur.fetchall() != [tuple(row[CATALOG[PRODUCT].index(f)] for f in fields) for row in linked[PRODUCT]]:
                raise TransitionFailure('integrity', checkpoint)
    return len(expected)
