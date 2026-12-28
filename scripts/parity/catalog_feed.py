"""Shared catalog, isolated laboratory only. Never replays commercial services."""
from django.db import connection
from apps.core.transition import TransitionFailure

BRAND = 'products_brand'
CATEGORY = 'products_productcategory'
PRODUCT = 'products_product'
KIT = 'products_productcomposition'
POLICY = 'products_companyproductpolicy'
LOCATION = 'inventory_stocklocation'
BALANCE = 'inventory_stockbalance'
CATALOG = {
    LOCATION: ('id','name','active'),
    BRAND: ('id', 'name', 'active'),
    CATEGORY: ('id', 'name', 'active'),
    PRODUCT: ('id', 'sku', 'name', 'unit', 'kind', 'minimum', 'active', 'quantity',
              'value', 'average_cost', 'brand_id', 'category_id', 'markup', 'fixed_sale_price'),
    KIT: ('id', 'quantity', 'component_id', 'kit_id'),
    BALANCE: ('id','quantity','product_id','location_id','average_cost','value'),
}
LINKS = {BALANCE: {'product_id': PRODUCT, 'location_id': LOCATION},
         PRODUCT: {'brand_id': BRAND, 'category_id': CATEGORY},
         KIT: {'component_id': PRODUCT, 'kit_id': PRODUCT}}


def prepare_catalog():
    from .tax_feed import guard
    guard()
    with connection.cursor() as cur:
        cur.execute("""CREATE TABLE lab_primary(id bigint PRIMARY KEY,quantity numeric(18,4),
                       value numeric(24,6),average_cost numeric(24,6))""")
        for table in (*CATALOG, POLICY):
            cur.execute(f"""CREATE TRIGGER lab_catalog_lock BEFORE UPDATE OR DELETE ON {table}
                            FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")


def apply_catalog(table, old, new, position):
    from .tax_feed import guard
    guard()
    fields = CATALOG[table]
    if table == BALANCE:
        fields += ('company_id',)
        old = [*old, 1] if old else None
        new = [*new, 1] if new else None
    key = (old or new)[0]
    conflict = TransitionFailure('conflict', position, 1)
    with connection.cursor() as cur:
        if new:
            if key != new[0]:
                raise conflict
            for field, parent in LINKS.get(table, {}).items():
                ref = new[fields.index(field)]
                if ref is not None:
                    cur.execute('SELECT 1 FROM lab_imported WHERE relation=%s AND id=%s', (parent, ref))
                    if not cur.fetchone():
                        raise conflict
        if old:
            cur.execute('SELECT 1 FROM lab_imported WHERE relation=%s AND id=%s', (table, key))
            if not cur.fetchone():
                raise conflict
            if table == PRODUCT:
                cur.execute("""SELECT 1 FROM lab_primary WHERE id=%s AND quantity=%s AND value=%s
                               AND average_cost=%s""", [key, *old[7:10]])
                if not cur.fetchone():
                    raise conflict
                cur.execute('SELECT quantity,value,average_cost FROM products_product WHERE id=%s FOR UPDATE', (key,))
                totals = cur.fetchone()
                if not totals:
                    raise conflict
                old = [*old[:7], *totals, *old[10:]]
            # Compare native types, including nullable numeric values and booleans.
            cur.execute(f"SELECT 1 FROM {table} WHERE " +
                        ' AND '.join(f'{f} IS NOT DISTINCT FROM %s' for f in fields) + ' FOR UPDATE', old)
            if not cur.fetchone():
                raise conflict
        cur.execute("SET LOCAL mvet.lab_apply='on'")
        if old is None:
            cur.execute(f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join(['%s']*len(fields))}) "
                        "ON CONFLICT DO NOTHING", new)
            if not cur.rowcount:
                raise conflict
            cur.execute('INSERT INTO lab_imported VALUES(%s,%s)', (table, key))
            cur.execute(f"""SELECT setval(pg_get_serial_sequence(%s,'id'),
                greatest((SELECT max(id) FROM {table}),nextval(pg_get_serial_sequence(%s,'id'))))""",
                        (table, table))
        if table == PRODUCT:
            sync_policy(cur, old, new, conflict)
            if new:
                cur.execute("""INSERT INTO lab_primary VALUES(%s,%s,%s,%s)
                               ON CONFLICT(id) DO UPDATE SET quantity=excluded.quantity,
                               value=excluded.value, average_cost=excluded.average_cost""", [key,*new[7:10]])
            else:
                cur.execute('DELETE FROM lab_primary WHERE id=%s', (key,))
        if old and new:
            assignments = ','.join(f'{f}=%s' for f in fields[1:])
            cur.execute(f'UPDATE {table} SET {assignments} WHERE id=%s', [*new[1:], key])
        elif old:
            cur.execute(f'DELETE FROM {table} WHERE id=%s', (key,))
            cur.execute('DELETE FROM lab_imported WHERE relation=%s AND id=%s', (table, key))
        cur.execute("SET LOCAL mvet.lab_apply='off'")
    return 'inserted' if not old else 'updated' if new else 'deleted'


def sync_policy(cur, old, new, conflict):
    def settings(row):
        return [row[CATALOG[PRODUCT].index(f)] for f in ('minimum','markup','fixed_sale_price')]

    if not old:
        cur.execute(f"""INSERT INTO {POLICY}(company_id,product_id,minimum,markup,fixed_sale_price)
                        VALUES(1,%s,%s,%s,%s) RETURNING id""", [new[0], *settings(new)])
        cur.execute('INSERT INTO lab_imported VALUES(%s,%s)', (POLICY, cur.fetchone()[0]))
        return
    cur.execute(f"""SELECT id FROM {POLICY} WHERE company_id=1 AND product_id=%s
        AND minimum=%s AND markup IS NOT DISTINCT FROM %s AND fixed_sale_price IS NOT DISTINCT FROM %s
        AND id IN (SELECT id FROM lab_imported WHERE relation=%s) FOR UPDATE""",
        [old[0], *settings(old), POLICY])
    match = cur.fetchone()
    if not match:
        raise conflict
    if new:
        cur.execute(f'UPDATE {POLICY} SET minimum=%s,markup=%s,fixed_sale_price=%s WHERE id=%s',
                    [*settings(new), match[0]])
    else:
        cur.execute(f'SELECT 1 FROM {POLICY} WHERE product_id=%s AND company_id<>1', (old[0],))
        if cur.fetchone():
            raise conflict
        cur.execute(f'DELETE FROM {POLICY} WHERE id=%s', match)
        cur.execute('DELETE FROM lab_imported WHERE relation=%s AND id=%s', (POLICY, match[0]))


def reconcile_balances(cur, position):
    """Check source totals against imported locations before projecting shared inventory."""
    cur.execute("""
        SELECT p.id FROM lab_primary p LEFT JOIN (
            SELECT product_id, sum(quantity) q, sum(value) v,
                   sum(quantity) FILTER(WHERE quantity>0) pq, sum(value) FILTER(WHERE quantity>0) pv
            FROM inventory_stockbalance WHERE company_id=1 AND id IN
                (SELECT id FROM lab_imported WHERE relation='inventory_stockbalance')
            GROUP BY product_id
        ) b ON p.id=b.product_id
        WHERE p.quantity<>coalesce(b.q,0) OR p.value<>coalesce(b.v,0)
           OR p.average_cost<>round(coalesce(b.pv/nullif(b.pq,0),b.v/nullif(b.q,0),p.average_cost),6)
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)
    cur.execute("SET LOCAL mvet.lab_apply='on'")
    cur.execute("""
        WITH totals AS (
            SELECT p.id, coalesce(sum(b.quantity),0) q, coalesce(sum(b.value),0) v,
                coalesce(round(sum(b.value) FILTER(WHERE b.quantity>0) /
                    nullif(sum(b.quantity) FILTER(WHERE b.quantity>0),0),6),
                    round(sum(b.value) FILTER(WHERE b.quantity<0) /
                    nullif(sum(b.quantity) FILTER(WHERE b.quantity<0),0),6),p.average_cost) avg_cost
            FROM lab_primary p LEFT JOIN inventory_stockbalance b ON b.product_id=p.id
            GROUP BY p.id
        )
        UPDATE products_product p SET quantity=t.q,value=t.v,average_cost=t.avg_cost
        FROM totals t WHERE p.id=t.id AND
        (p.quantity,p.value,p.average_cost) IS DISTINCT FROM (t.q,t.v,t.avg_cost)""")
    cur.execute("SET LOCAL mvet.lab_apply='off'")
