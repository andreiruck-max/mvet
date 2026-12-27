"""Shared catalog, isolated laboratory only. Never replays commercial services."""
from django.db import connection
from apps.core.transition import TransitionFailure

BRAND = 'products_brand'
CATEGORY = 'products_productcategory'
PRODUCT = 'products_product'
KIT = 'products_productcomposition'
POLICY = 'products_companyproductpolicy'
CATALOG = {
    BRAND: ('id', 'name', 'active'),
    CATEGORY: ('id', 'name', 'active'),
    PRODUCT: ('id', 'sku', 'name', 'unit', 'kind', 'minimum', 'active', 'quantity',
              'value', 'average_cost', 'brand_id', 'category_id', 'markup', 'fixed_sale_price'),
    KIT: ('id', 'quantity', 'component_id', 'kit_id'),
}
LINKS = {PRODUCT: {'brand_id': BRAND, 'category_id': CATEGORY},
         KIT: {'component_id': PRODUCT, 'kit_id': PRODUCT}}


def prepare_catalog():
    from .tax_feed import guard
    guard()
    with connection.cursor() as cur:
        for table in (*CATALOG, POLICY):
            cur.execute(f"""CREATE TRIGGER lab_catalog_lock BEFORE UPDATE OR DELETE ON {table}
                            FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")


def apply_catalog(table, old, new, position):
    from .tax_feed import guard
    guard()
    fields = CATALOG[table]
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
