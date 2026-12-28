"""Direct expenses in the synthetic, one-way PostgreSQL stream."""
import json

from apps.core.transition import TransitionFailure

EXPENSE = 'expenses_expense'
REVISION = 'expenses_expenserevision'
RULE = 'expenses_classificationrule'
EXPENSES = {
    RULE: tuple('id name priority field operator value active category_id'.split()),
    EXPENSE: tuple("""id key fingerprint document_date competence description counterparty amount
        category_snapshot classification rule_snapshot cost_center notes status recurrence_index
        recurrence_enabled revision created_at cancelled_at cancellation_reason actor_id category_id
        recurrence_of_id supplier_id title_id""".split()),
    REVISION: tuple('id number reason before after created_at actor_id expense_id'.split()),
}


def authorize_edit(cur, new, pending, position, title_table):
    revision = dict(zip(EXPENSES[REVISION], new))
    key = (EXPENSE, revision['expense_id'])
    if key in pending or not (revision['reason'] or '').strip():
        raise TransitionFailure('integrity', position, 1)
    if 'expense' not in json.loads(revision['after']):
        # Reclassification uses the ordinary trigger, without edit privileges.
        pending[key] = (None, None)
        return
    pending[key] = ('mvet.expense_edit', revision['id'])
    cur.execute('SELECT title_id FROM expenses_expense WHERE company_id=1 AND id=%s', (key[1],))
    row = cur.fetchone()
    if not row:
        raise TransitionFailure('conflict', position, 1)
    if row[0] is not None:
        title_key = (title_table, str(row[0]))
        if title_key in pending:
            raise TransitionFailure('integrity', position, 1)
        pending[title_key] = pending[key]


def verify_expenses(cur, position):
    cur.execute("""SELECT e.id FROM expenses_expense e
        LEFT JOIN finance_financialtitle t ON t.id=e.title_id AND t.company_id=e.company_id
        WHERE e.company_id=1 AND e.id IN (SELECT id FROM lab_imported WHERE relation='expenses_expense')
          AND ((e.title_id IS NULL AND e.category_snapshot->>'nature' IS DISTINCT FROM 'DEPRECIATION')
            OR (e.title_id IS NOT NULL AND (t.id IS NULL OR t.source<>'expense' OR t.direction<>'PAY'
                OR e.amount<>t.amount OR e.document_date<>t.date OR e.description<>t.description
                OR t.purchase_installment_id IS NOT NULL OR t.sale_id IS NOT NULL
                OR (e.status='CANCELLED')<>(t.status='CANCELLED')))) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)
    cur.execute("""SELECT t.id FROM finance_financialtitle t
        WHERE t.company_id=1 AND t.source='expense'
          AND t.id IN (SELECT id FROM lab_imported WHERE relation='finance_financialtitle')
          AND NOT EXISTS (SELECT FROM expenses_expense e WHERE e.title_id=t.id AND e.company_id=1
              AND e.id IN (SELECT id FROM lab_imported WHERE relation='expenses_expense')) LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)
