"""Exercise both directions of fiscal documents with no external requests."""
from django.db import connection, transaction, IntegrityError
from apps.finance.models import FinancialEntry, FinancialTitle
from apps.integrations.models import InvoiceImport, PurchaseInvoiceImport, ImportRun, BlingStockCorrection
from apps.inventory.models import StockMovement
from .purchase_scenario import seed as seed_purchase


def seed(src):
    seed_purchase(src)
    src.execute("""UPDATE sales_sale SET source='bling', external_id='S1' WHERE id=1;
        UPDATE purchases_purchase SET source='bling', external_id='P1' WHERE id=41;
        INSERT INTO integrations_invoiceimport VALUES
            (401,'S1',repeat('1',44),'001','A','2026-01-03','5','{"amount":20}','abc',1,
             'IMPORTED','',false,now(),now(),1,1,'{"amount":20}','{}');
        INSERT INTO integrations_purchaseinvoiceimport VALUES
            (402,'P1',repeat('2',44),'NF-41','A','2026-01-04','{"amount":12}','{"amount":12}',
             'def',1,'',false,now(),1,41,false,'{}');
        INSERT INTO integrations_productalias VALUES(403,'BASE','UN',1,98000);
        INSERT INTO integrations_purchaseimportissue VALUES(404,1,'Revisar',now(),1);
        INSERT INTO integrations_importrun VALUES
            (405,'2026-01-01','2026-01-05',1,5,2,1,false,'Histórico',now(),now(),888,1,'[1]','SALE');
        INSERT INTO integrations_blingstockcorrection VALUES
            (406,gen_random_uuid(),'{}','stock','OUT','Teste','PENDING','',now(),NULL,888,98000);
        INSERT INTO integrations_reviewdefaults VALUES(1,'Full',77001,97001,77001,97002)""")


def exercise(case, src, state, run):
    def ledger():
        return [list(model.objects.order_by('pk').values()) for model in (FinancialEntry, FinancialTitle, StockMovement)]

    before = ledger()
    with connection.cursor() as cur:
        cur.execute("""SELECT d.buyer_check, p.company_id, p.id FROM lab_integrations_purchaseinvoiceimport d
                       JOIN purchases_purchase p ON d.purchase_id=p.id""")
        case.assertEqual(cur.fetchall(), [('UNKNOWN',1,41)])
        with case.assertRaises(IntegrityError), transaction.atomic():
            cur.execute('DELETE FROM lab_integrations_invoiceimport')
    src.execute("""UPDATE integrations_invoiceimport SET discrepancy=true,revision=2,source='{"amount":21}';
        UPDATE integrations_purchaseinvoiceimport SET review_overrides='{"freight":2}',revision=2;
        DELETE FROM integrations_purchaseimportissue;
        UPDATE integrations_importrun SET errors=0,error_ids='[]';
        UPDATE integrations_blingstockcorrection SET status='DONE',finished_at=now()""")
    case.assertTrue(run())
    case.assertTrue(run())
    previous = state.checkpoint
    src.execute("""DELETE FROM integrations_productalias;
        UPDATE integrations_invoiceimport SET sale_id=99999""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    with connection.cursor() as cur:
        cur.execute("""SELECT sale_id,source->>'amount',approved_source->>'amount',discrepancy
                       FROM lab_integrations_invoiceimport""")
        case.assertEqual(cur.fetchall(), [(1,'21','20',True)])
        cur.execute("""SELECT count(*) FROM lab_integrations_productalias""")
        case.assertEqual(cur.fetchone(), (1,))
        cur.execute('SELECT count(*) FROM lab_integrations_purchaseimportissue')
        case.assertEqual(cur.fetchone(), (0,))
    case.assertEqual(ledger(), before)
    for model in (InvoiceImport, PurchaseInvoiceImport, ImportRun, BlingStockCorrection):
        case.assertFalse(model.objects.exists())
