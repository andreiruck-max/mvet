"""Exercise the full synthetic publication across committed worker cycles."""
from datetime import date

import psycopg
from .restart_probe import measure, restart
from unittest.mock import Mock, patch

from django.db import connection

from apps.commissions.models import Payee
from apps.commissions.services import balance
from apps.core.models import AuditLog
from apps.finance.models import FinancialAccount, FinancialEntry, FinancialTitle, DuePayment
from apps.inventory.models import StockBalance
from apps.products.models import Product
from apps.reporting.selectors import dre
from .purchase_scenario import receive_stock
from .worker import cycle, run


def exercise(case, src, state, slot, admin):
    db = src.info.dbname
    period = dict(start=date(2026, 1, 1), end=date(2026, 1, 31))
    agro = FinancialAccount.objects.create(company_id=2, name='Conta CDC', kind='BANK',
                                            opening_balance=300, opening_date=period['start'])
    case.assertEqual(balance(Payee.objects.get(pk=401)), 0)
    case.assertEqual(StockBalance.objects.get(pk=97000).quantity, 0)
    with src.transaction():
        receive_stock(src)
        src.execute("""INSERT INTO finance_financialoperation VALUES
            (82,gen_random_uuid(),'pay','SETTLEMENT','POSTED','2026-01-10','Pagamento',5,0,0,5,now(),888,NULL,44);
            INSERT INTO finance_financialentry VALUES(83,-5,80,82);
            UPDATE finance_financialtitle SET settled=5,revision=1 WHERE id=44;
            UPDATE finance_duepayment SET enabled=false,operation_id=82 WHERE id=75;
            INSERT INTO commissions_command VALUES
            (410,gen_random_uuid(),'three',now(),'REVERSE_RECEIPT','Estorno','{}','{}',888);
            INSERT INTO commissions_entry VALUES
            (411,'2026-01-11',-10.5,-1,410,407,403,'{"basis":"PROFIT"}');
            UPDATE commissions_commissionplan SET revision=2 WHERE id=402;
            INSERT INTO core_auditlog SELECT n,now(),'products.Product','98000','volume','{}','{}',888
                FROM generate_series(1001,4000) n""")
    src.execute("UPDATE products_product SET name='Último lote' WHERE id=98000")
    # First consume the change committed during the snapshot, then stop between batches.
    with patch('scripts.parity.tax_feed.BATCH_SIZE', 1):
        case.assertEqual(cycle(db, slot), 'draining')
    case.assertEqual(Product.objects.get(pk=98000).name, 'Revisado')
    case.assertFalse(FinancialEntry.objects.exists())
    state.refresh_from_db()
    before = measure(src, slot, 'before')
    case.assertEqual(before[1], state.checkpoint)
    case.assertGreater(state.pending, 3000)
    connection.close()
    restarted = restart(src, admin)
    with psycopg.connect(dbname=db, autocommit=True) as probe:
        after = measure(probe, slot, 'reopened')
        if restarted:
            case.assertNotEqual(before[0], after[0])
        case.assertEqual(before[1], after[1])
    state.refresh_from_db()
    case.assertEqual(state.checkpoint, before[1])
    case.assertEqual(cycle(db, slot), 'draining')
    state.refresh_from_db()
    case.assertEqual(state.pending, 1)
    case.assertEqual(AuditLog.objects.filter(operation='volume').count(), 3000)
    case.assertEqual(FinancialTitle.objects.get(pk=44).settled, 5)
    case.assertEqual(balance(Payee.objects.get(pk=401)), -1)
    connection.close()
    stop = Mock()
    stop.is_set.return_value = False
    stop.wait.side_effect = [False, True]
    case.assertEqual(run(db, slot, stop), 'stopped')
    state.refresh_from_db()
    case.assertEqual((state.pending, state.lag_seconds), (0, 0))
    case.assertEqual(Product.objects.get(pk=98000).name, 'Último lote')
    stock = StockBalance.objects.get(pk=97000)
    case.assertEqual((stock.quantity, stock.value, stock.average_cost), (2, 12, 6))
    case.assertEqual(FinancialEntry.objects.get().amount, -5)
    case.assertFalse(DuePayment.objects.exists())
    case.assertEqual(balance(Payee.objects.get(pk=401)), -1)
    case.assertEqual(dre(period)['expenses']['OPERATING'], 13)
    case.assertEqual(dre(period, company_id=2)['expenses']['OPERATING'], 0)
    agro.refresh_from_db()
    case.assertEqual(agro.opening_balance, 300)
    case.assertEqual(AuditLog.objects.filter(operation='volume').count(), 3000)
    with psycopg.connect(dbname=db, autocommit=True) as probe:
        final = measure(probe, slot, 'drained')
        case.assertEqual(final[1], state.checkpoint)
        case.assertNotEqual(before[1], final[1])
        # Only the isolated cluster used by this exercise. A drained queue alone
        # does not imply that the restart position has advanced.
        probe.execute('CHECKPOINT')
        case.assertEqual(cycle(db, slot), 'idle')
        checkpointed = measure(probe, slot, 'checkpointed')
        case.assertEqual(checkpointed[1], final[1])
        for n in range(2):
            probe.execute("""INSERT INTO core_auditlog VALUES
                (%s,now(),'products.Product','98000','retention','{}','{}',888)""", (5001+n,))
            case.assertEqual(cycle(db, slot), 'idle')
            probe.execute('CHECKPOINT')
        state.refresh_from_db()
        followup = measure(probe, slot, 'followup')
        case.assertEqual(followup[1], state.checkpoint)
        case.assertGreater(followup[4], before[4])
        case.assertEqual(AuditLog.objects.filter(operation='retention').count(), 2)
        case.assertEqual(FinancialEntry.objects.get().amount, -5)
