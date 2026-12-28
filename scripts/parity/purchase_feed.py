"""Closed contracts for stock purchases in the synthetic Mercadovet stream."""
from apps.core.transition import TransitionFailure

SUPPLIER = 'purchases_supplier'
PURCHASE = 'purchases_purchase'
LINE = 'purchases_purchaseitem'
TERM = 'purchases_purchaseinstallment'
PURCHASES = {
    SUPPLIER: tuple('id legal_name trade_name document contact phone email notes active created_at updated_at'.split()),
    PURCHASE: tuple("""id key fingerprint revision document series date discount freight other_costs
        products_total total notes status received_date created_at confirmed_at received_at cancelled_at
        cancellation_reason source external_id cancelled_by_id confirmed_by_id created_by_id location_id
        receipt_id received_by_id reversal_id supplier_id acquisition_kind external_freight account_id taxes_reviewed""".split()),
    LINE: tuple("""id quantity unit_cost subtotal allocated_total landed_unit_cost sku_snapshot name_snapshot
        movement_id product_id purchase_id category_id category_snapshot moves_stock nonstock_total discount
        difal fiscal_components invoice_other_tax invoice_st ipi ncm recoverable_tax st expense_date""".split()),
    TERM: tuple('id number due_date amount status notes purchase_id'.split()),
}


def verify_purchases(cur, position):
    # Contract dates are historical. Rescheduling changes only the title's due date.
    cur.execute("""SELECT i.id FROM purchases_purchaseinstallment i
        JOIN purchases_purchase p ON p.id=i.purchase_id AND p.company_id=i.company_id
        LEFT JOIN finance_financialtitle t ON t.purchase_installment_id=i.id AND t.company_id=i.company_id
        LEFT JOIN LATERAL (
            SELECT e.after->>'amount' AS amount, e.after->>'due_date' AS due_date
            FROM finance_financialtitlerevision e
            WHERE e.title_id=t.id AND e.company_id=t.company_id
              AND e.id IN (SELECT id FROM lab_imported WHERE relation='finance_financialtitlerevision')
            ORDER BY e.number DESC LIMIT 1
        ) edited ON true
        WHERE i.company_id=1 AND i.id IN (SELECT id FROM lab_imported WHERE relation='purchases_purchaseinstallment')
        AND ((p.status IN ('ORDERED','RECEIVED') AND t.id IS NULL)
          OR (p.status='CANCELLED' AND i.status<>'CANCELLED')
          OR (t.id IS NOT NULL AND (t.id NOT IN (SELECT id FROM lab_imported WHERE relation='finance_financialtitle')
            OR t.direction<>'PAY' OR t.source<>'purchase' OR t.sale_id IS NOT NULL
            OR t.amount<>coalesce(edited.amount::numeric,i.amount)
            OR t.due_date<>coalesce(edited.due_date,i.due_date::text)::date
            OR (i.status='CANCELLED')<>(t.status='CANCELLED')))) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT p.id FROM purchases_purchase p
        LEFT JOIN inventory_stockoperation o ON o.id=p.receipt_id AND o.company_id=p.company_id
        LEFT JOIN inventory_stockoperation r ON r.id=p.reversal_id AND r.company_id=p.company_id
        WHERE p.company_id=1 AND p.id IN (SELECT id FROM lab_imported WHERE relation='purchases_purchase')
        AND ((p.status IN ('ORDERED','RECEIVED') AND p.acquisition_kind='NORMAL'
              AND p.total<>(SELECT coalesce(sum(i.amount),0) FROM purchases_purchaseinstallment i
                           WHERE i.purchase_id=p.id AND i.company_id=p.company_id))
          OR (p.status='RECEIVED' AND o.id IS NULL)
          OR (o.id IS NOT NULL AND (o.kind<>'PUR_RECEIPT' OR p.status NOT IN ('RECEIVED','CANCELLED')
              OR (p.status='CANCELLED' AND r.id IS NULL)))
          OR (r.id IS NOT NULL AND (p.status<>'CANCELLED' OR o.id IS NULL
              OR r.kind<>'PUR_RETURN' OR r.reversal_of_id IS DISTINCT FROM o.id))
          OR EXISTS (SELECT FROM purchases_purchaseitem i
                LEFT JOIN inventory_stockmovement m ON m.id=i.movement_id AND m.company_id=i.company_id
                WHERE i.purchase_id=p.id AND i.company_id=p.company_id AND
                (m.operation_id IS DISTINCT FROM p.receipt_id OR (m.id IS NOT NULL AND
                    (m.product_id<>i.product_id OR m.location_id<>p.location_id
                     OR m.quantity<>i.quantity OR m.value+m.cost_variance<>i.allocated_total))))) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)
