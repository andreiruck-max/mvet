"""The comparison history is separate from the transactional ledger and live Bling."""
from django.db import connection, IntegrityError, transaction
from apps.finance.models import FinancialAccount, FinancialEntry
from apps.integrations.models import BlingConnection, BlingBankAccount, BlingBankRun, BlingBankEntry
from .sales_scenario import seed_receivable


def seed(src):
    seed_receivable(src)
    src.execute("""INSERT INTO integrations_blingbankaccount VALUES(501,'A','Histórica',1);
        INSERT INTO integrations_blingbanklink VALUES(502,'2026-01-01',100,true,NULL,80,888,501);
        INSERT INTO integrations_blingbankentry VALUES
            (503,'E','2026-01-02',25,'Crédito','','','','',false,true,now(),502);
        INSERT INTO integrations_blingbankday VALUES(504,'2026-01-02',now(),502)""")


def exercise(case, src, state, run):
    def current():
        return [list(model.objects.order_by('pk').values()) for model in
                (FinancialAccount, FinancialEntry, BlingConnection, BlingBankAccount, BlingBankRun, BlingBankEntry)]

    case.assertFalse(BlingBankAccount.objects.filter(pk=501).exists())
    case.assertFalse(BlingBankEntry.objects.filter(pk=503).exists())
    case.assertFalse(FinancialEntry.objects.exists())
    FinancialAccount.objects.create(pk=999, company_id=2, name='Agro', kind='BANK',
                                    opening_date='2026-01-01', opening_balance=55)
    baseline = current()
    with connection.cursor() as cur:
        cur.execute('SELECT amount FROM lab_integrations_blingbankentry WHERE company_id=1')
        case.assertEqual(cur.fetchone(), (25,))
        with case.assertRaises(IntegrityError), transaction.atomic():
            cur.execute('UPDATE lab_integrations_blingbankentry SET amount=0')
    src.execute("""UPDATE integrations_blingbankentry SET present=false, deleted=true;
        INSERT INTO integrations_blingbankentry VALUES
            (505,'F','2026-01-02',23,'Ajustado','','','','',false,true,now(),502);
        UPDATE integrations_blingbankday SET checked_at=now()""")
    case.assertTrue(run())
    case.assertTrue(run())
    previous = state.checkpoint
    src.execute("""DELETE FROM integrations_blingbankday;
        UPDATE integrations_blingbanklink SET account_id=999""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    with connection.cursor() as cur:
        cur.execute("""SELECT count(*),sum(amount) FILTER (WHERE present AND NOT deleted)
                       FROM lab_integrations_blingbankentry""")
        case.assertEqual(cur.fetchone(), (2,23))
        cur.execute('SELECT count(*) FROM lab_integrations_blingbankday')
        case.assertEqual(cur.fetchone(), (1,))
    case.assertEqual(current(), baseline)
