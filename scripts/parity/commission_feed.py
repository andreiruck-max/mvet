"""Import historical commissions without invoking settlement or recalculation services."""
from apps.core.transition import TransitionFailure
from .channel_feed import PAYEE

SETTINGS = 'commissions_commissionsettings'
PLAN = 'commissions_commissionplan'
PART = 'commissions_installment'
COMMAND = 'commissions_command'
EVENT = 'commissions_entry'
PAYMENT = 'commissions_payment'
ALLOCATION = 'commissions_allocation'
LINK = 'commissions_titlelink'
IMMUTABLE = (COMMAND, EVENT, PAYMENT, ALLOCATION, LINK)
COMMISSIONS = {
    SETTINGS: ('id', 'default_rate'),
    PLAN: tuple('id customer rate rate_source base total override_total cancelled revision created_at sale_id payee_id basis'.split()),
    PART: tuple('id number due_date amount forecast plan_id'.split()),
    COMMAND: tuple('id key fingerprint created_at kind reason before after actor_id'.split()),
    EVENT: tuple('id date received released command_id reversal_of_id installment_id terms'.split()),
    PAYMENT: tuple('id date period amount method command_id payee_id reversal_of_id'.split()),
    ALLOCATION: ('id', 'amount', 'entry_id', 'payment_id'),
    LINK: tuple('id reason created_at actor_id payee_id title_id'.split()),
}
REFERENCES = {'payee_id': PAYEE, 'plan_id': PLAN, 'command_id': COMMAND,
              'installment_id': PART, 'entry_id': EVENT, 'payment_id': PAYMENT}


def verify_commissions(cur, position):
    # Only check closed source transactions. Negative partner balances are valid.
    cur.execute("""SELECT p.id FROM commissions_commissionplan p
        JOIN sales_sale s ON s.id=p.sale_id AND s.company_id=p.company_id
        LEFT JOIN commissions_installment i ON i.plan_id=p.id AND i.company_id=p.company_id
        WHERE p.company_id=1 AND p.id IN (SELECT id FROM lab_imported WHERE relation='commissions_commissionplan')
        GROUP BY p.id,s.id HAVING count(i.id)=0 OR sum(i.forecast)<>p.total
            OR p.cancelled<>(s.status='CANCELLED') OR (NOT p.cancelled AND s.commission<>p.total)
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT i.id FROM commissions_installment i
        JOIN commissions_commissionplan p ON p.id=i.plan_id AND p.company_id=i.company_id
        LEFT JOIN commissions_entry e ON e.installment_id=i.id AND e.company_id=i.company_id
        WHERE i.company_id=1 AND i.id IN (SELECT id FROM lab_imported WHERE relation='commissions_installment')
        GROUP BY i.id,p.id HAVING sum(e.received) NOT BETWEEN 0 AND i.amount
          OR sum(e.released)<>CASE WHEN p.cancelled THEN 0 ELSE round(i.forecast*sum(e.received)/i.amount,2) END
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT e.id FROM commissions_entry e
        LEFT JOIN commissions_entry original ON original.id=e.reversal_of_id
        LEFT JOIN commissions_allocation a ON a.entry_id=e.id
        WHERE e.id IN (SELECT id FROM lab_imported WHERE relation='commissions_entry')
        GROUP BY e.id,original.id HAVING
          (e.received<0)<>(e.reversal_of_id IS NOT NULL)
          OR (original.id IS NOT NULL AND (original.installment_id<>e.installment_id
              OR original.received<>-e.received OR e.date<original.date))
          OR sum(a.amount) NOT BETWEEN 0 AND greatest(e.released,0) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT p.id FROM commissions_payment p
        LEFT JOIN commissions_payment original ON original.id=p.reversal_of_id
        LEFT JOIN commissions_allocation a ON a.payment_id=p.id
        LEFT JOIN commissions_allocation prior ON prior.payment_id=original.id AND prior.entry_id=a.entry_id
        LEFT JOIN commissions_entry e ON e.id=a.entry_id
        LEFT JOIN commissions_installment i ON i.id=e.installment_id
        LEFT JOIN commissions_commissionplan plan ON plan.id=i.plan_id
        WHERE p.id IN (SELECT id FROM lab_imported WHERE relation='commissions_payment')
        GROUP BY p.id,original.id HAVING sum(a.amount) IS DISTINCT FROM p.amount
          OR bool_or(plan.payee_id<>p.payee_id OR e.released<=0 OR e.date>p.date
                     OR sign(a.amount)<>sign(p.amount))
          OR (original.id IS NOT NULL AND (original.payee_id<>p.payee_id OR p.date<original.date
              OR original.amount<>-p.amount OR bool_or(prior.amount IS DISTINCT FROM -a.amount)))
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT p.id FROM commissions_payment p
        JOIN commissions_command c ON c.id=p.command_id
        LEFT JOIN finance_financialoperation o ON o.id::text=c.after->>'operation_id'
            AND o.company_id=p.company_id AND o.kind='SETTLEMENT'
            AND o.id IN (SELECT id FROM lab_imported WHERE relation='finance_financialoperation')
        LEFT JOIN commissions_titlelink l ON l.title_id=o.title_id AND l.payee_id=p.payee_id
            AND l.id IN (SELECT id FROM lab_imported WHERE relation='commissions_titlelink')
        WHERE p.id IN (SELECT id FROM lab_imported WHERE relation='commissions_payment')
          AND c.after ? 'operation_id'
          AND (l.id IS NULL OR o.principal<>p.amount OR o.date<>p.date OR o.interest<>0 OR o.discount<>0)
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT c.after->>'operation_id' FROM commissions_payment p
        JOIN commissions_command c ON c.id=p.command_id
        WHERE p.id IN (SELECT id FROM lab_imported WHERE relation='commissions_payment')
          AND c.after ? 'operation_id'
        GROUP BY c.after->>'operation_id' HAVING count(*)>1 LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)

    cur.execute("""SELECT l.id FROM commissions_titlelink l
        JOIN finance_financialtitle t ON t.id=l.title_id
        WHERE l.id IN (SELECT id FROM lab_imported WHERE relation='commissions_titlelink')
          AND (t.company_id<>1 OR t.direction<>'PAY' OR t.category<>'ACCRUED_COMMISSION'
               OR t.source<>'manual' OR t.opening OR t.sale_id IS NOT NULL
               OR t.purchase_installment_id IS NOT NULL) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)
