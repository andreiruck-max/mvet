"""Check the whole cancellation chain before reconciling original item consumption."""
from apps.core.transition import TransitionFailure

RECOVERY = 'sales_salerecovery'
FIELDS = tuple("""id key created_at reason before_revision before_fees after_fees cancellation_snapshot
                actor_id original_operation_id recovery_operation_id returned_operation_id sale_id""".split())


def original_issues(cur, position):
    cur.execute("""SELECT r.sale_id,s.stock_operation_id,r.original_operation_id,
            r.returned_operation_id,r.recovery_operation_id,r.before_revision,s.revision,
            a.kind,b.kind,b.reversal_of_id,c.kind,c.reversal_of_id,c.actor_id,r.actor_id
        FROM sales_salerecovery r JOIN sales_sale s ON s.id=r.sale_id AND s.company_id=1
        JOIN inventory_stockoperation a ON a.id=r.original_operation_id AND a.company_id=1
        JOIN inventory_stockoperation b ON b.id=r.returned_operation_id AND b.company_id=1
        JOIN inventory_stockoperation c ON c.id=r.recovery_operation_id AND c.company_id=1
        WHERE r.company_id=1 AND r.id IN (SELECT id FROM lab_imported WHERE relation='sales_salerecovery')
        ORDER BY r.sale_id,r.before_revision""")
    chains = {}
    predecessors = set()
    roots = {}
    latest_by_sale = {}
    first_issue = {}
    for sale, latest, original, returned, recovered, revision, current, kind, undo, first, redo, second, actor, author in cur.fetchall():
        if (kind != 'SALE_OUT' or undo != 'SALE_RETURN' or redo != 'SALE_OUT'
                or first != original or second != returned or actor != author or revision >= current
                or original != chains.get(sale, original) or original in predecessors or recovered in roots):
            raise TransitionFailure('integrity', position)
        latest_by_sale[sale] = latest
        first_issue.setdefault(sale, original)
        chains[sale] = recovered
        predecessors.add(original)
        roots[recovered] = first_issue[sale]
    if not chains:
        return {}
    if chains != latest_by_sale or any(key in predecessors for key in chains.values()):
        raise TransitionFailure('integrity', position)
    cur.execute("""SELECT r.id,m.product_id,m.location_id
        FROM sales_salerecovery r
        LEFT JOIN inventory_stockmovement m ON m.company_id=1 AND m.operation_id IN
            (r.original_operation_id,r.returned_operation_id,r.recovery_operation_id)
        WHERE r.company_id=1 AND r.id IN (SELECT id FROM lab_imported WHERE relation='sales_salerecovery')
        GROUP BY r.id,m.product_id,m.location_id
        HAVING count(DISTINCT m.operation_id)<>3
          OR sum(m.quantity) FILTER (WHERE m.operation_id<>r.original_operation_id)<>0
          OR sum(m.quantity) FILTER (WHERE m.operation_id<>r.recovery_operation_id)<>0
          OR sum(m.value+m.cost_variance) FILTER (WHERE m.operation_id<>r.original_operation_id)<>0
          OR sum(m.value+m.cost_variance) FILTER (WHERE m.operation_id<>r.recovery_operation_id)<>0
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)
    return roots
