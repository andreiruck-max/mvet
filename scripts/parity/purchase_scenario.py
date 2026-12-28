"""Purchase snapshot followed by goods receipt, payment and a rejected transaction."""
from django.db import IntegrityError, transaction
from apps.purchases.models import Purchase, Supplier
from apps.finance.models import FinancialTitle, FinancialEntry
from apps.inventory.models import StockBalance


def seed(src):
    src.execute("""INSERT INTO finance_financialaccount VALUES
        (80,'Conta CDC','Laboratório','BANK',100,'2026-01-01',true,now());
        INSERT INTO purchases_supplier VALUES
        (40,'Fornecedor CDC','','123','','','','',true,now(),now());
        INSERT INTO purchases_purchase VALUES
        (41,gen_random_uuid(),'order',1,'NF-41','A','2026-01-04',0,2,0,10,12,'','ORDERED',
         NULL,now(),now(),NULL,NULL,'','manual','',NULL,888,888,97001,NULL,NULL,NULL,40,'NORMAL',0,80,true);
        INSERT INTO purchases_purchaseitem VALUES
        (42,2,5,10,12,6,'BASE','Inicial',NULL,98000,41,NULL,'{}',true,0,0,0,'{"ipi":"0"}',0,0,0,'',0,0,NULL);
        INSERT INTO purchases_purchaseinstallment VALUES(43,1,'2026-01-20',12,'PENDING','',41);
        INSERT INTO finance_financialtitle VALUES
        (44,gen_random_uuid(),'purchase-41','PAY','Compra 41','Fornecedor CDC','2026-01-04','2026-01-20',
         12,0,'PRINCIPAL',false,'','OPEN',now(),0,'purchase','',80,888,43,NULL)""")


def exercise(case, src, state, run):
    order = Purchase.objects.get(pk=41, company_id=1)
    title = FinancialTitle.objects.get(pk=44, company_id=1)
    case.assertEqual(order.supplier_document_snapshot, '123')
    case.assertEqual(order.items.get().fiscal_components, {'ipi': '0'})
    case.assertEqual(order.installments.get(), title.purchase_installment)
    case.assertEqual(order.total, title.amount)
    case.assertTrue(order.taxes_reviewed)
    with case.assertRaises(IntegrityError), transaction.atomic():
        Supplier.objects.filter(pk=40).update(document='999')
    src.execute("""UPDATE purchases_supplier SET document='456' WHERE id=40;
        INSERT INTO inventory_stockoperation VALUES
        (99005,gen_random_uuid(),'receipt','PUR_RECEIPT','2026-01-05','Entrada',now(),888,NULL);
        INSERT INTO inventory_stockmovement VALUES(99006,2,12,6,0,2,0,12,5,6,97001,98000,99005,5,0);
        UPDATE inventory_stockbalance SET quantity=2,value=12,average_cost=6 WHERE id=97000;
        UPDATE products_product SET quantity=2,value=12,average_cost=6 WHERE id=98000;
        UPDATE purchases_purchaseitem SET movement_id=99006 WHERE id=42;
        UPDATE purchases_purchase SET status='RECEIVED',received_date='2026-01-05',received_by_id=888,
            received_at=now(),receipt_id=99005,revision=2 WHERE id=41""")
    case.assertTrue(run())
    order.refresh_from_db()
    case.assertEqual(order.supplier.document, '456')
    case.assertEqual(order.supplier_document_snapshot, '123')
    case.assertEqual(order.received_by.username, 'historical-actor')
    case.assertEqual(order.items.get().movement.operation_id, order.receipt_id)
    src.execute("""WITH original AS (
            SELECT jsonb_build_object('direction',direction,'description',description,
                'counterparty',counterparty,'date',date::text,'due_date',due_date::text,
                'amount',amount::text,'account_id',account_id,'category',category,
                'opening',opening,'notes',notes,'revision',revision) AS image
            FROM finance_financialtitle WHERE id=44)
        INSERT INTO finance_financialtitlerevision
            SELECT 60,1,'Correção contratual',image,
                image || '{"amount":"11.50","due_date":"2026-01-22","revision":1}',now(),888,44
            FROM original;
        UPDATE finance_financialtitle SET amount=11.50,due_date='2026-01-22',revision=1 WHERE id=44""")
    case.assertTrue(run())
    title.refresh_from_db()
    case.assertEqual(str(title.amount), '11.50')
    case.assertEqual(title.edits.get().actor.username, 'historical-actor')
    case.assertEqual(title.purchase_installment.amount, 12)
    case.assertEqual(title.purchase_installment.due_date.day, 20)
    case.assertEqual(title.due_date.day, 22)
    src.execute("""INSERT INTO finance_financialoperation VALUES
        (82,gen_random_uuid(),'pay','SETTLEMENT','POSTED','2026-01-10','Pagamento',5,0,0,5,now(),888,NULL,44);
        INSERT INTO finance_financialentry VALUES(83,-5,80,82);
        UPDATE finance_financialtitle SET settled=5,revision=2 WHERE id=44""")
    case.assertTrue(run())
    case.assertTrue(run())
    title.refresh_from_db()
    case.assertEqual(title.settled, 5)
    case.assertEqual(FinancialEntry.objects.get(account_id=80).amount, -5)
    case.assertEqual(StockBalance.objects.get(pk=97000).quantity, 2)
    case.assertFalse(Purchase.objects.filter(company_id=2).exists())
    src.execute("""INSERT INTO finance_financialoperation VALUES
        (84,gen_random_uuid(),'undo','REVERSAL','POSTED','2026-01-11','Estorno',0,0,0,5,now(),888,82,NULL);
        INSERT INTO finance_financialentry VALUES(85,5,80,84);
        UPDATE finance_financialtitle SET settled=0,revision=3 WHERE id=44""")
    case.assertTrue(run())
    src.execute("""UPDATE finance_financialtitle SET status='CANCELLED',revision=4 WHERE id=44;
        UPDATE purchases_purchaseinstallment SET status='CANCELLED' WHERE id=43;
        INSERT INTO inventory_stockoperation VALUES
        (99007,gen_random_uuid(),'cancel','PUR_RETURN','2026-01-12','Devolução',now(),888,99005);
        INSERT INTO inventory_stockmovement VALUES(99008,-2,-12,6,2,0,12,0,6,5,97001,98000,99007,6,0);
        UPDATE inventory_stockbalance SET quantity=0,value=0,average_cost=5 WHERE id=97000;
        UPDATE products_product SET quantity=0,value=0,average_cost=5 WHERE id=98000;
        UPDATE purchases_purchase SET status='CANCELLED',cancelled_by_id=888,cancelled_at=now(),
            cancellation_reason='Devolução',reversal_id=99007,revision=3 WHERE id=41""")
    case.assertTrue(run())
    case.assertTrue(run())
    order.refresh_from_db()
    title.refresh_from_db()
    case.assertEqual(order.reversal.reversal_of_id, order.receipt_id)
    case.assertEqual(order.installments.get().status, 'CANCELLED')
    case.assertEqual(title.status, 'CANCELLED')
    case.assertEqual(title.settled, 0)
    case.assertEqual(StockBalance.objects.get(pk=97000).quantity, 0)
    case.assertEqual(list(FinancialEntry.objects.filter(account_id=80).order_by('id')
                          .values_list('amount', flat=True)), [-5, 5])
    previous = state.checkpoint
    src.execute("""UPDATE purchases_supplier SET document='789' WHERE id=40;
        INSERT INTO purchases_purchase SELECT 51,gen_random_uuid(),'new',1,'NF-51',series,date,
            discount,freight,other_costs,products_total,total,notes,'ORDERED',NULL,now(),now(),NULL,NULL,'',
            source,external_id,NULL,888,888,location_id,NULL,NULL,NULL,supplier_id,acquisition_kind,
            external_freight,account_id,taxes_reviewed FROM purchases_purchase WHERE id=41;
        INSERT INTO purchases_purchaseinstallment VALUES(53,1,'2026-01-20',12,'PENDING','',51);
        INSERT INTO finance_financialtitle VALUES
        (54,gen_random_uuid(),'purchase-51','PAY','Compra 51','Fornecedor CDC','2026-01-04','2026-01-20',
         13,0,'PRINCIPAL',false,'','OPEN',now(),0,'purchase','',80,888,53,NULL)""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertEqual(Supplier.objects.get(pk=40).document, '456')
    title.refresh_from_db()
    case.assertEqual(str(title.amount), '11.50')
    case.assertFalse(Purchase.objects.filter(pk=51).exists())
    case.assertFalse(FinancialTitle.objects.filter(pk=54).exists())
