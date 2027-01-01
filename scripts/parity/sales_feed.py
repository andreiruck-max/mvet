"""Explicit sales contracts for the isolated PostgreSQL laboratory."""
from django.db import connection
from apps.core.transition import TransitionFailure
from .catalog_feed import PRODUCT, LOCATION
from .recovery_feed import RECOVERY, FIELDS as RECOVERY_FIELDS, original_issues
from .settings_feed import SETTINGS_HISTORY, SETTINGS_TARGETS, prepare_settings
from .document_feed import DOCUMENTS, DOCUMENT_TARGETS, prepare_documents
from .bank_history_feed import BANK_HISTORY, BANK_TARGETS, prepare_bank_history
from .notification_feed import NOTIFICATIONS, TARGETS, prepare_notifications, verify_notifications
from .crm_feed import BATCH, archive_batch, CRM, ARCHIVES, HISTORY, CONTACT, REQUEST, owner_column, verify_crm
from .audit_feed import AUDIT, FIELDS, append_audit, prepare_audit, reserve_ids
from .commission_feed import (COMMISSIONS, IMMUTABLE, REFERENCES, SETTINGS, PLAN,
                              PART, EVENT, PAYMENT, LINK, verify_commissions)
from .channel_feed import CHANNEL, PAYEE
from .purchase_feed import SUPPLIER, PURCHASE, LINE, TERM, PURCHASES, verify_purchases
from .purchase_feed import CHART, CLASSIFICATION, OBLIGATION
from .expense_feed import EXPENSE, EXPENSES, REVISION, RULE, authorize_edit, verify_expenses
from .ledger_feed import OP, MOVE

SALE = 'sales_sale'
ITEM = 'sales_saleitem'
USE = 'sales_saleconsumption'
EXTRA = 'sales_saleextracost'
RATE = 'sales_taxratechange'
TAX = 'sales_saletaxrevision'
COST = 'sales_salecostrevision'
CORRECTION = 'sales_salecorrection'
REVISIONS = {RECOVERY: ('mvet.sale_recovery','key'),
             TAX: ('mvet.tax_revision','change_id'),
             COST: ('mvet.sale_cost_revision','key'),
             CORRECTION: ('mvet.sale_correction','key')}
ACCOUNT = 'finance_financialaccount'
TITLE = 'finance_financialtitle'
EDIT = 'finance_financialtitlerevision'
OPERATION = 'finance_financialoperation'
ENTRY = 'finance_financialentry'
DUE = 'finance_duepayment'
ARCHIVE = 'lab_duepayment'
SNAPSHOT = 'inventory_inventorysnapshot'
INVENTORY_HISTORY = {
    SNAPSHOT: ('id','day','version','generated','payload','digest','actor_id'),
    'inventory_openingimport': ('id', 'digest', 'created_at', 'report', 'actor_id'),
    'inventory_inventoryreconciliation': ('id', 'base_date', 'digest', 'created_at', 'report', 'actor_id'),
}

SALES = {
    **INVENTORY_HISTORY,
    SALE: tuple("""id key creation_fingerprint revision date invoice_number invoice_series products_amount
        discount shipping_received shipping_paid fees difal commission other_costs tax_override tax_reason
        notes status tax_snapshot tax_amount cmv minimum_margin created_at confirmed_at cancelled_at
        cancellation_reason external_id source cancelled_by_id confirmed_by_id created_by_id location_id
        return_operation_id stock_operation_id channel_id tax_rule_id extra_costs_total revenue_adjustment
        revenue_adjustment_reason cmv_adjustment commission_manual_total commission_payee_id customer_name
        commission_installments""".split()),
    ITEM: tuple('id quantity sku_snapshot name_snapshot unit_cost cmv product_id sale_id'.split()),
    USE: ('id','movement_id','item_id'),
    EXTRA: ('id','name','amount','sale_id'),
    RATE: tuple('id effective_from rate base reason created_at actor_id rule_id'.split()),
    TAX: tuple('id before_amount after_amount before_snapshot after_snapshot sale_id change_id'.split()),
    COST: tuple('id key created_at reason before_revision before_adjustment after_adjustment before after actor_id sale_id'.split()),
    ACCOUNT: tuple('id name institution kind opening_balance opening_date active created_at'.split()),
    **PURCHASES,
    TITLE: tuple('''id key fingerprint direction description counterparty date due_date amount settled category
        opening notes status created_at revision source external_id account_id actor_id purchase_installment_id sale_id'''.split()),
    OBLIGATION: ('id', 'kind', 'purchase_id', 'title_id'),
    **EXPENSES,
    EDIT: tuple('id number reason before after created_at actor_id title_id'.split()),
    OPERATION: tuple('''id key fingerprint kind status date description principal interest discount actual created_at
        actor_id reversal_of_id title_id'''.split()),
    DUE: tuple('id enabled message updated_at account_id actor_id operation_id title_id'.split()),
    ENTRY: ('id','amount','account_id','operation_id'),
    **COMMISSIONS,
    **CRM,
    **NOTIFICATIONS,
    **BANK_HISTORY,
    **DOCUMENTS,
    **SETTINGS_HISTORY,
    RECOVERY: RECOVERY_FIELDS,
    AUDIT: FIELDS,
    CORRECTION: tuple('id key created_at reason before_revision before after actor_id sale_id'.split()),
}
PARENTS = {'default_stock_location_id': LOCATION,
           'original_operation_id': OP, 'returned_operation_id': OP, 'recovery_operation_id': OP,
           'default_channel_id': CHANNEL, 'full_channel_id': CHANNEL,
           'default_location_id': LOCATION, 'full_location_id': LOCATION,
           'contact_id': CONTACT, **REFERENCES, 'recurrence_of_id': EXPENSE, 'expense_id': EXPENSE,
           'category_id': CHART, 'parent_id': CHART, 'supplier_id': SUPPLIER, 'purchase_id': PURCHASE, 'purchase_installment_id': TERM,
           'receipt_id': OP, 'reversal_id': OP, 'account_id': ACCOUNT, 'title_id': TITLE, 'operation_id': OPERATION, 'reversal_of_id': OPERATION,
           'change_id': RATE, 'location_id': LOCATION, 'channel_id': CHANNEL, 'commission_payee_id': PAYEE,
           'stock_operation_id': OP, 'return_operation_id': OP, 'product_id': PRODUCT,
           'sale_id': SALE, 'movement_id': MOVE, 'item_id': ITEM}


def destination(table):
    # Never expose a source schedule to the destination's payment worker.
    if table in SETTINGS_TARGETS:
        return SETTINGS_TARGETS[table]
    if table in DOCUMENT_TARGETS:
        return DOCUMENT_TARGETS[table]
    if table in BANK_TARGETS:
        return BANK_TARGETS[table]
    if table in TARGETS:
        return TARGETS[table]
    return ARCHIVE if table == DUE else ARCHIVES.get(table, table)


def prepare_sales():
    from .tax_feed import guard
    guard()
    with connection.cursor() as cur:
        prepare_audit(cur)
        prepare_notifications(cur)
        prepare_bank_history(cur)
        prepare_documents(cur)
        prepare_settings(cur)
        for source, target in ARCHIVES.items():
            cur.execute(f'CREATE TABLE {target} (LIKE {source} INCLUDING ALL)')
        crm_tables = [destination(name) for name in CRM if name != BATCH]
        cur.execute('CREATE TABLE lab_duepayment (LIKE finance_duepayment INCLUDING ALL)')
        for table in (*INVENTORY_HISTORY, *crm_tables, SETTINGS, PLAN, PART, ARCHIVE, SALE, ITEM, EXTRA, ACCOUNT, TITLE, OPERATION, EXPENSE, RULE, *PURCHASES):
            cur.execute(f"""CREATE TRIGGER lab_sale_lock BEFORE UPDATE OR DELETE ON {table}
                            FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")


def mapped(table, row, database, position):
    if not row:
        return row
    actors = [f for f in SALES[table] if f.endswith('_by_id') or f in ('actor_id','owner_id')]
    if (table in NOTIFICATIONS or table in SETTINGS_HISTORY) and 'user_id' in SALES[table]:
        actors.append('user_id')
    if not actors:
        return row
    result = list(row)
    with connection.cursor() as cur:
        for field in actors:
            index = SALES[table].index(field)
            if row[index] is not None:
                cur.execute('SELECT target_id FROM lab_actor WHERE source_db=%s AND source_id=%s',
                            (database, row[index]))
                match = cur.fetchone()
                if not match:
                    raise TransitionFailure('conflict', position, 1)
                result[index] = match[0]
    return tuple(result)


def write_sale(table, old, new, database, position):
    from .tax_feed import guard
    guard()
    fields = SALES[table]
    if table == AUDIT:
        if old or not new:
            raise TransitionFailure('conflict', position, 1)
        with connection.cursor() as cur:
            append_audit(cur, database, position, new[-1], mapped(table, new, database, position))
        return 'inserted'
    old = mapped(table, old, database, position)
    new = mapped(table, new, database, position)
    if table == BATCH:
        with connection.cursor() as cur:
            return archive_batch(cur, old, new, position)
    table = destination(table)
    key = (old or new)[0]
    conflict = TransitionFailure('conflict', position, 1)
    scope = '' if table in (SUPPLIER, LINK) else f'{owner_column(table)}=1 AND'
    if (old and table in (*INVENTORY_HISTORY, USE, RATE, ENTRY, EDIT, OBLIGATION, REVISION, *HISTORY, *IMMUTABLE, *REVISIONS)) or (not new and table in (SALE, TITLE, OPERATION, ACCOUNT, PURCHASE, SUPPLIER, EXPENSE, PLAN, SETTINGS, CONTACT, REQUEST)) or (new and new[0] != key):
        raise conflict
    with connection.cursor() as cur:
        if new:
            for field, value in zip(fields, new):
                if value is None:
                    continue
                if field == 'reversal_of_id' and table in (EVENT, PAYMENT):
                    cur.execute('SELECT 1 FROM lab_imported WHERE relation=%s AND id=%s', (table, value))
                elif table == CLASSIFICATION and field == 'item_id':
                    cur.execute('SELECT 1 FROM lab_imported WHERE relation=%s AND id=%s', (LINE, value))
                elif field in PARENTS:
                    cur.execute('SELECT 1 FROM lab_imported WHERE relation=%s AND id=%s', (PARENTS[field], value))
                elif field in ('tax_rule_id','rule_id'):
                    cur.execute('SELECT 1 FROM lab_tax_owner WHERE id=%s', (value,))
                else:
                    continue
                if not cur.fetchone():
                    raise conflict
        if old:
            cur.execute(f"""SELECT 1 FROM {table} WHERE {scope}
                id IN (SELECT id FROM lab_imported WHERE relation=%s) AND """ +
                ' AND '.join(f'"{f}" IS NOT DISTINCT FROM %s' for f in fields) + ' FOR UPDATE',
                [table,*old])
            if not cur.fetchone():
                raise conflict
        cur.execute("SET LOCAL mvet.lab_apply='on'")
        if not old:
            if table == SNAPSHOT:
                import json
                from apps.inventory.services import _fingerprint
                payload = json.loads(new[4])
                if (_fingerprint(payload) != new[5] or str(payload.get('day')) != str(new[1])
                        or str(payload.get('version')) != str(new[2]) or payload.get('owner',1) != 1):
                    raise conflict
                cur.execute('SELECT id,digest FROM inventory_inventorysnapshot WHERE legacy AND company_id=1 AND coalesce(source_id,id)=%s', (key,))
                existing = cur.fetchone()
                if existing:
                    if existing[1] != new[5]:
                        raise conflict
                    return 'unchanged'
                fields = (*fields, 'legacy', 'source_id')
                new = (*new, True, key)
                cur.execute('SELECT 1 FROM inventory_inventorysnapshot WHERE id=%s', (key,))
                if cur.fetchone():
                    cur.execute("SELECT nextval(pg_get_serial_sequence('inventory_inventorysnapshot','id'))")
                    key = cur.fetchone()[0]
                    new = (key, *new[1:])
            if table == TITLE:
                fields = (*fields, 'receipt_plan')
                new = (*new, '[]')
            if table == LINE:
                fields = (*fields, 'credit_evidence')
                new = (*new, '')
            if table not in (SUPPLIER, LINK):
                fields = (*fields, owner_column(table))
                new = (*new, 1)
            cur.execute(f"INSERT INTO {table} ({','.join(connection.ops.quote_name(f) for f in fields)}) "
                        f"VALUES ({','.join(['%s']*len(fields))}) ON CONFLICT DO NOTHING", new)
            if not cur.rowcount:
                raise conflict
            cur.execute('INSERT INTO lab_imported VALUES(%s,%s)', (table, key))
            cur.execute(f"""SELECT setval(pg_get_serial_sequence(%s,'id'),
                greatest((SELECT max(id) FROM {table}),nextval(pg_get_serial_sequence(%s,'id'))))""",
                        (table,table))
        elif new:
            assignments = ','.join(f'"{field}"=%s' for field in fields[1:])
            cur.execute(f'UPDATE {table} SET {assignments} WHERE {scope} id=%s', [*new[1:],key])
        else:
            cur.execute(f'DELETE FROM {table} WHERE {scope} id=%s', (key,))
            cur.execute('DELETE FROM lab_imported WHERE relation=%s AND id=%s', (table,key))
        cur.execute("SET LOCAL mvet.lab_apply='off'")
    return 'inserted' if not old else 'updated' if new else 'deleted'


def snapshot_sales(copy, position):
    # The destination accepts items and installments only under draft parents.
    from .tax_feed import guard
    from .coverage_schema import contracts
    from .publication import check_publication
    guard()
    check_publication(copy, contracts(), position)
    with connection.cursor() as cur:
        cur.execute('LOCK TABLE core_auditlog IN SHARE ROW EXCLUSIVE MODE')
        reserve_ids(cur, copy.execute('SELECT max(id) FROM core_auditlog').fetchone()[0])
    final = []
    for table, fields in SALES.items():
        select = ','.join(f'"{f}"::text' for f in fields)
        for row in copy.execute(f"SELECT {select} FROM {table} ORDER BY id"):
            values = list(row)
            # A reparented account may refer to a newer parent. Link after all inserts.
            if table == CHART and values[fields.index('parent_id')] is not None:
                root = values.copy()
                root[fields.index('parent_id')] = None
                final.append((table, root, values))
                values = root
            if table in (SALE, PURCHASE):
                index = fields.index('status')
                if values[index] != 'DRAFT':
                    draft = values.copy()
                    draft[index] = 'DRAFT'
                    final.append((table, draft, values))
                    values = draft
            write_sale(table, None, values, copy.info.dbname, position)
    for table, draft, values in final:
        write_sale(table, draft, values, copy.info.dbname, position)
    with connection.cursor() as cur:
        verify_sales(cur, position)


def verify_sales(cur, position):
    original_issues(cur, position)
    verify_notifications(cur, position)
    verify_crm(cur, position)
    verify_commissions(cur, position)
    verify_purchases(cur, position)
    verify_expenses(cur, position)
    cur.execute('''SELECT d.id FROM lab_duepayment d
        LEFT JOIN finance_financialtitle t ON t.id=d.title_id AND t.company_id=d.company_id
        LEFT JOIN finance_financialaccount a ON a.id=d.account_id AND a.company_id=d.company_id
        LEFT JOIN finance_financialoperation o ON o.id=d.operation_id AND o.company_id=d.company_id
        WHERE d.company_id<>1 OR t.id IS NULL OR t.direction<>'PAY'
          OR (d.account_id IS NOT NULL AND a.id IS NULL)
          OR (d.operation_id IS NOT NULL AND (o.title_id IS DISTINCT FROM d.title_id OR o.kind<>'SETTLEMENT'))
        LIMIT 1''')
    if cur.fetchone():
        raise TransitionFailure('integrity', position)
    cur.execute("""SELECT t.id FROM finance_financialtitle t
        LEFT JOIN finance_financialoperation o ON o.title_id=t.id AND o.company_id=1
            AND o.kind='SETTLEMENT' AND o.status='POSTED'
        LEFT JOIN finance_financialoperation r ON r.reversal_of_id=o.id AND r.company_id=1
        WHERE t.company_id=1 AND t.id IN (SELECT id FROM lab_imported WHERE relation='finance_financialtitle')
        GROUP BY t.id HAVING t.settled<>coalesce(sum(o.principal) FILTER(WHERE r.id IS NULL),0)
            OR (t.status='CANCELLED' AND t.settled<>0) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT s.id FROM sales_sale s
        LEFT JOIN inventory_stockoperation issue ON issue.id=s.stock_operation_id
        LEFT JOIN inventory_stockoperation ret ON ret.id=s.return_operation_id
        WHERE s.company_id=1 AND s.id IN (SELECT id FROM lab_imported WHERE relation='sales_sale')
          AND ((s.status='CONFIRMED' AND issue.id IS NULL)
            OR (issue.id IS NOT NULL AND issue.kind<>'SALE_OUT')
            OR (s.status='CANCELLED' AND issue.id IS NOT NULL AND ret.id IS NULL)
            OR (ret.id IS NOT NULL AND (s.status<>'CANCELLED' OR issue.id IS NULL
                OR ret.kind<>'SALE_RETURN' OR ret.reversal_of_id IS DISTINCT FROM issue.id)))
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT s.id FROM sales_sale s
        LEFT JOIN sales_saleextracost e ON e.sale_id=s.id AND e.company_id=s.company_id
        WHERE s.company_id=1 AND s.id IN (SELECT id FROM lab_imported WHERE relation='sales_sale')
        GROUP BY s.id HAVING s.extra_costs_total<>coalesce(sum(e.amount),0) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)


def apply_event(cur, table, old, new, database, position, pending):
    from django.db import ProgrammingError
    # A revision authorizes exactly one update within this source transaction.
    setting = None
    if table == REVISION and new and not old:
        authorize_edit(cur, new, pending, position, TITLE)
    elif table == EXPENSE and old and new and (EXPENSE, old[0]) in pending:
        setting, value = pending.pop((EXPENSE, old[0]))
        if setting:
            cur.execute("SELECT set_config(%s,%s,true)", (setting, value))
    elif table == EDIT and new and not old:
        data = dict(zip(SALES[table], new))
        key = (TITLE, data['title_id'])
        if key in pending or not (data['reason'] or '').strip():
            raise TransitionFailure('integrity', position, 1)
        pending[key] = ('mvet.title_edit', data['id'])
    elif table == TITLE and old and new and (TITLE, old[0]) in pending:
        setting, value = pending.pop((TITLE, old[0]))
        cur.execute("SELECT set_config(%s,%s,true)", (setting, value))
    elif table in REVISIONS and new and not old:
        data = dict(zip(SALES[table], new))
        key = data['sale_id']
        if key in pending:
            raise TransitionFailure('integrity', position, 1)
        name, field = REVISIONS[table]
        pending[key] = (name, data[field])
    elif table == SALE and old and new and old[0] in pending:
        status = SALES[SALE].index('status')
        required = 'CANCELLED' if pending[old[0]][0] == 'mvet.sale_recovery' else 'CONFIRMED'
        if old[status] != required or new[status] != 'CONFIRMED':
            raise TransitionFailure('integrity', position, 1)
        setting, value = pending.pop(old[0])
        cur.execute("SELECT set_config(%s,%s,true)", (setting,value))
    try:
        action = write_sale(table, old, new, database, position)
    except ProgrammingError as exc:
        if getattr(exc.__cause__, 'sqlstate', None) != 'P0001':
            raise
        raise TransitionFailure('integrity', position, 1) from exc
    if setting:
        cur.execute("SELECT set_config(%s,'',true)", (setting,))
    return action
