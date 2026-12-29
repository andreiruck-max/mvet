"""Append-only inventory history in the isolated PostgreSQL rehearsal."""
from django.db import connection
from apps.core.transition import TransitionFailure
from .catalog_feed import LOCATION, PRODUCT

OP = 'inventory_stockoperation'
MOVE = 'inventory_stockmovement'
LEDGER = {
    OP: ('id','key','fingerprint','kind','date','reason','created_at','actor_id','reversal_of_id'),
    MOVE: ('id','quantity','value','unit_cost','before_quantity','after_quantity','before_value',
           'after_value','before_average','after_average','location_id','product_id','operation_id',
           'before_local_average','cost_variance'),
}


def prepare_ledger():
    from .tax_feed import guard
    guard()
    with connection.cursor() as cur:
        cur.execute("""CREATE TABLE lab_actor(source_db text, source_id bigint,
            target_id bigint UNIQUE NOT NULL REFERENCES auth_user(id), PRIMARY KEY(source_db,source_id))""")
        cur.execute("""CREATE TABLE lab_running(product_id bigint, location_id bigint, quantity numeric(18,4),
                       PRIMARY KEY(product_id,location_id))""")


def approve_actor(admin, database, source_id, target):
    from django.core.exceptions import PermissionDenied
    from apps.core.services import audit
    from .tax_feed import guard
    guard()
    if not admin.is_active or not admin.is_superuser or not database.startswith('test_mvet_cdc_'):
        raise PermissionDenied
    with connection.cursor() as cur:
        cur.execute('INSERT INTO lab_actor VALUES(%s,%s,%s)', (database, source_id, target.pk))
    audit(admin, target, 'cdc_stock_actor', after={'source': database, 'actor': source_id})


def translated(row, database, position):
    with connection.cursor() as cur:
        cur.execute('SELECT target_id FROM lab_actor WHERE source_db=%s AND source_id=%s', (database,row[7]))
        match = cur.fetchone()
        if not match:
            raise TransitionFailure('conflict', position, 1)
        return (*row[:7], match[0], row[8])


def append(table, old, new, database, position):
    from .tax_feed import guard
    guard()
    if old or not new:
        raise TransitionFailure('conflict', position, 1)
    fields = LEDGER[table] + ('company_id',)
    with connection.cursor() as cur:
        if table == OP:
            new = translated(new, database, position)
            refs = [(OP, new[8])] if new[8] is not None else []
            if new[3] == 'REVERSAL' and not refs:
                raise TransitionFailure('integrity', position, 1)
            values = (*new, 1)
        else:
            refs = [(LOCATION,new[10]), (PRODUCT,new[11]), (OP,new[12])]
            fields += ('owner_before_quantity','owner_after_quantity','owner_before_value',
                       'owner_after_value','local_before_quantity')
            cur.execute("""INSERT INTO lab_running VALUES(%s,%s,%s)
                           ON CONFLICT (product_id,location_id) DO UPDATE
                           SET quantity=lab_running.quantity+excluded.quantity
                           RETURNING quantity-%s::numeric""", (new[11],new[10],new[1],new[1]))
            values = (*new, 1, *new[4:8], cur.fetchone()[0])
        for ref in refs:
            cur.execute('SELECT 1 FROM lab_imported WHERE relation=%s AND id=%s', ref)
            if not cur.fetchone():
                raise TransitionFailure('conflict', position, 1)
        cur.execute(f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join(['%s']*len(fields))}) "
                    "ON CONFLICT DO NOTHING", values)
        if not cur.rowcount:
            raise TransitionFailure('conflict', position, 1)
        cur.execute('INSERT INTO lab_imported VALUES(%s,%s)', (table, new[0]))
        cur.execute(f"""SELECT setval(pg_get_serial_sequence(%s,'id'),
            greatest((SELECT max(id) FROM {table}),nextval(pg_get_serial_sequence(%s,'id'))))""",
            (table,table))
    return 'inserted'


def verify_ledger(cur, position):
    cur.execute("""SELECT r.id FROM inventory_stockoperation r
        JOIN inventory_stockmovement m ON m.operation_id IN (r.id,r.reversal_of_id)
        WHERE r.company_id=1 AND r.kind IN ('REVERSAL','PUR_RETURN')
        AND r.id IN (SELECT id FROM lab_imported WHERE relation='inventory_stockoperation')
        GROUP BY r.id,m.product_id,m.location_id
        HAVING sum(m.quantity)<>0 OR sum(m.value)<>0 OR sum(m.cost_variance)<>0
        OR count(*) FILTER(WHERE m.operation_id=r.id)<>count(*) FILTER(WHERE m.operation_id<>r.id)
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)
    cur.execute("""WITH history AS (
        SELECT product_id,location_id,sum(quantity) q,sum(value) v
        FROM inventory_stockmovement WHERE company_id=1
        AND id IN (SELECT id FROM lab_imported WHERE relation='inventory_stockmovement')
        GROUP BY product_id,location_id
    ), balances AS (
        SELECT product_id,location_id,quantity,value FROM inventory_stockbalance WHERE company_id=1
        AND id IN (SELECT id FROM lab_imported WHERE relation='inventory_stockbalance')
    )
    SELECT 1 FROM history FULL JOIN balances USING(product_id,location_id)
    WHERE coalesce(q,0)<>coalesce(quantity,0) OR coalesce(v,0)<>coalesce(value,0) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)


def verify_sale_costs(cur, costs, position, recovered=()):
    cur.execute("""SELECT o.id,-sum(m.value+m.cost_variance)
        FROM inventory_stockoperation o JOIN inventory_stockmovement m ON m.operation_id=o.id
        WHERE o.company_id=1 AND m.company_id=1 AND o.kind='SALE_OUT'
        AND o.id IN (SELECT id FROM lab_imported WHERE relation='inventory_stockoperation')
        GROUP BY o.id ORDER BY o.id""")
    recovered = dict(recovered)
    actual = {pk: value for pk,value in cur.fetchall()}
    if any(pk not in actual or actual[pk] != actual.get(original) for pk,original in recovered.items()):
        raise TransitionFailure('integrity', position)
    if sorted((pk,value) for pk,value in actual.items() if pk not in recovered) != costs:
        raise TransitionFailure('integrity', position)


def verify_item_costs(cur, items, position, recovered=()):
    """Each original issue must support exactly one sale line, including kit components."""
    from apps.inventory.services import quant
    cur.execute("""SELECT m.id,m.operation_id,-(m.value+m.cost_variance)
        FROM inventory_stockmovement m JOIN inventory_stockoperation o ON o.id=m.operation_id
        WHERE m.company_id=1 AND o.company_id=1 AND o.kind='SALE_OUT'
        AND m.id IN (SELECT id FROM lab_imported WHERE relation='inventory_stockmovement')""")
    recovered = dict(recovered)
    available = {pk: (operation, value) for pk, operation, value in cur.fetchall() if operation not in recovered}
    for operation, item, quantity, unit_cost, cmv, movements in items:
        if not movements or quantity <= 0:
            raise TransitionFailure('integrity', position)
        cost = 0
        for movement in movements:
            issue = available.pop(movement, None)
            if issue is None or issue[0] != operation:
                raise TransitionFailure('integrity', position)
            cost += issue[1]
        if cost != cmv or quant(cost / quantity) != unit_cost:
            raise TransitionFailure('integrity', position)
    if available:
        raise TransitionFailure('integrity', position)
