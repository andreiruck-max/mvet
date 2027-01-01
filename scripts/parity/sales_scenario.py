"""Disposable source for historical and live sales with full row images."""
from django.db import connection
from apps.sales.models import Sale, SaleConsumption
from apps.inventory.models import StockBalance
from .settings_feed import COMPANY, NEW_COMPANY_FIELDS
from .sales_feed import SALES, prepare_sales, snapshot_sales
from .channel_feed import apply_channel, CHANNEL, PAYEE
from .tax_feed import apply


def seed(src):
    src.execute("""DROP TABLE sales_saleconsumption,sales_saleitem,sales_sale;
        CREATE TABLE commissions_payee(id bigint PRIMARY KEY,name varchar(180),kind varchar(20),
            default_rate numeric(7,4),active boolean,user_id bigint);
        CREATE TABLE sales_saleschannel(id bigint PRIMARY KEY,name varchar(120),active boolean,
            commission_payee_id bigint REFERENCES commissions_payee);
        ALTER TABLE commissions_payee REPLICA IDENTITY FULL;
        ALTER TABLE sales_saleschannel REPLICA IDENTITY FULL;
        ALTER PUBLICATION lab_pub ADD TABLE commissions_payee,sales_saleschannel;
        INSERT INTO sales_saleschannel VALUES(77001,'Canal CDC',true,NULL);
        INSERT INTO sales_taxrule VALUES(77002,'Fiscal CDC',10,'2026-01-01',NULL,'PRODUCTS',true)""")
    for table, fields in SALES.items():
        with connection.cursor() as cur:
            cur.execute("""SELECT attname,format_type(atttypid,atttypmod) FROM pg_attribute
                WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped AND attname NOT IN ('owning_company_id','company_id','receipt_plan','group_transfer_id',
                    'buyer_check','supplier_document_snapshot','credit_evidence','receipt_number','credit_title_id','commission_payment_id')
                ORDER BY attnum""", (table,))
            types = dict(cur.fetchall())
        if table == 'inventory_inventorysnapshot':
            types.pop('legacy')
            types.pop('source_id')
        if table == COMPANY:
            for field in NEW_COMPANY_FIELDS:
                types.pop(field)
        if tuple(types) != fields:
            raise ValueError((table,tuple(types)))
        definitions = ','.join(f'"{f}" {types[f]}' for f in fields)
        src.execute(f'CREATE TABLE {table}({definitions},PRIMARY KEY(id))')
        src.execute(f'ALTER TABLE {table} REPLICA IDENTITY FULL')
        src.execute(f'ALTER PUBLICATION lab_pub ADD TABLE {table}')
    src.execute("""INSERT INTO inventory_stockoperation VALUES
        (99003,gen_random_uuid(),'b','SALE_OUT','2026-01-03','Venda',now(),888,NULL);
        INSERT INTO inventory_stockmovement VALUES(99004,-1,-5,5,1,0,5,0,5,5,97001,98000,99003,5,0);
        UPDATE inventory_stockbalance SET quantity=0,value=0 WHERE id=97000;
        UPDATE products_product SET quantity=0,value=0 WHERE id=98000;
        INSERT INTO sales_sale VALUES(1,gen_random_uuid(),'fingerprint',1,'2026-01-03','001','A',
            20,1,2,3,1,0,0,0,NULL,'','','CONFIRMED','{"rate":"10"}',1.90,5,0,now(),now(),NULL,
            '','','manual',NULL,888,888,97001,NULL,99003,77001,77002,2.10,0,'',0,NULL,NULL,'Teste','[]');
        INSERT INTO sales_saleextracost VALUES(30,'Embalagem',1.10,1),(31,'Seguro',1,1);
        INSERT INTO sales_saleitem VALUES(10,1,'BASE','Inicial',5,5,98000,1);
        INSERT INTO sales_saleconsumption VALUES(11,99004,10)""")


def snapshot(copy, pos):
    prepare_sales()
    apply(None,copy.execute('SELECT * FROM sales_taxrule').fetchone(),pos)
    for table in (PAYEE, CHANNEL):
        for row in copy.execute(f'SELECT * FROM {table} ORDER BY id'):
            apply_channel(table, None, row, pos, source_db=copy.info.dbname)
    snapshot_sales(copy,pos)


def exercise(case, src, state, run):
    from decimal import Decimal
    from apps.finance.models import FinancialTitle
    sale = Sale.objects.get(pk=1, company_id=1)
    case.assertEqual(sale.contribution, Decimal('8.00'))
    case.assertEqual(sale.extra_costs.count(), 2)
    case.assertEqual(sale.channel.name, 'Canal CDC')
    case.assertEqual(sale.tax_rule.rate, 10)
    case.assertEqual(sale.tax_snapshot, {'rate': '10'})
    case.assertEqual(sale.commission_installments, [])
    case.assertEqual(sale.created_by.username, 'historical-actor')
    case.assertEqual(SaleConsumption.objects.get(item__sale=sale).movement_id, 99004)
    cancel(src)
    case.assertTrue(run())
    case.assertTrue(run())
    sale.refresh_from_db()
    case.assertEqual(sale.status, 'CANCELLED')
    case.assertEqual(sale.return_operation.reversal_of_id, sale.stock_operation_id)
    case.assertEqual(StockBalance.objects.get(pk=97000).quantity, 1)
    case.assertFalse(FinancialTitle.objects.filter(sale=sale).exists())
    src.execute("""INSERT INTO sales_sale VALUES(2,gen_random_uuid(),'draft',0,'2026-01-05','002','A',
        20,0,0,0,0,0,0,0,NULL,'','','DRAFT','{}',0,0,0,now(),NULL,NULL,
        '','','manual',NULL,NULL,888,97001,NULL,NULL,77001,77002,0,0,'',0,NULL,NULL,'Teste','[]');
        INSERT INTO sales_saleitem VALUES(20,1,'','',0,0,98000,2)""")
    case.assertTrue(run())
    src.execute("""INSERT INTO sales_saleextracost VALUES(32,'Seguro',2,2),(33,'Taxa',1,2);
        UPDATE sales_sale SET extra_costs_total=3 WHERE id=2""")
    case.assertTrue(run())
    src.execute("""DELETE FROM sales_saleextracost WHERE id=33;
        UPDATE sales_saleextracost SET amount=1.50 WHERE id=32;
        UPDATE sales_sale SET extra_costs_total=1.50 WHERE id=2""")
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertEqual(Sale.objects.get(pk=2).extra_costs.get().amount, Decimal('1.50'))
    src.execute("""INSERT INTO inventory_stockoperation VALUES
        (99007,gen_random_uuid(),'d','SALE_OUT','2026-01-05','Venda',now(),888,NULL);
        INSERT INTO inventory_stockmovement VALUES(99008,-1,-5,5,1,0,5,0,5,5,97001,98000,99007,5,0);
        UPDATE inventory_stockbalance SET quantity=0,value=0 WHERE id=97000;
        UPDATE products_product SET quantity=0,value=0 WHERE id=98000;
        INSERT INTO sales_saleconsumption VALUES(21,99008,20);
        UPDATE sales_saleitem SET sku_snapshot='BASE',name_snapshot='Revisado',cmv=5,unit_cost=5 WHERE id=20;
        UPDATE sales_sale SET status='CONFIRMED',confirmed_by_id=888,confirmed_at=now(),
            stock_operation_id=99007,cmv=5,tax_amount=2,revision=1 WHERE id=2""")
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertEqual(Sale.objects.get(pk=2).contribution, Decimal('11.50'))
    case.assertEqual(SaleConsumption.objects.filter(item__sale_id=2).count(),1)
    case.assertEqual(StockBalance.objects.get(pk=97000).quantity,0)
    case.assertFalse(FinancialTitle.objects.filter(sale_id=2).exists())
    previous = state.checkpoint
    src.execute("""UPDATE sales_sale SET status='CANCELLED',cancelled_by_id=888,cancelled_at=now(),
        return_operation_id=99001,cancellation_reason='Referência incorreta',revision=2 WHERE id=2""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertEqual(Sale.objects.get(pk=2).status, 'CONFIRMED')
    case.assertEqual(StockBalance.objects.get(pk=97000).quantity, 0)


def inconsistent_cost(case, src, state, run):
    src.execute("""INSERT INTO sales_sale VALUES(3,gen_random_uuid(),'draft',0,'2026-01-05','003','A',
        20,0,0,0,0,0,0,0,NULL,'','','DRAFT','{}',0,0,0,now(),NULL,NULL,
        '','','manual',NULL,NULL,888,97001,NULL,NULL,77001,77002,2,0,'',0,NULL,NULL,'Teste','[]');
        INSERT INTO sales_saleextracost VALUES(34,'Seguro',1.99,3)""")
    previous = state.checkpoint
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertFalse(Sale.objects.filter(pk=3).exists())
    case.assertEqual(Sale.objects.get(pk=1).extra_costs.count(), 2)


def revisions(case, src, state, run):
    from decimal import Decimal
    from apps.sales.models import SaleCostRevision, SaleCorrection, SaleTaxRevision
    from apps.inventory.models import StockMovement

    src.execute("""INSERT INTO sales_taxratechange VALUES
        (41,'2026-01-01',11,'PRODUCTS','Fechamento',now(),888,77002);
        INSERT INTO sales_saletaxrevision VALUES
        (42,1.90,2.09,'{"rate":"10"}','{"rate":"11"}',1,41);
        UPDATE sales_sale SET tax_amount=2.09,tax_snapshot='{"rate":"11"}' WHERE id=1;
        INSERT INTO sales_salecostrevision VALUES
        (43,gen_random_uuid(),now(),'Custo definitivo',1,0,0.75,'{"total":"5"}','{"total":"5.75"}',888,1);
        UPDATE sales_sale SET cmv_adjustment=0.75,revision=2 WHERE id=1;
        INSERT INTO sales_salecorrection
        SELECT 44,gen_random_uuid(),now(),'Frete corrigido',2,to_jsonb(s),
               to_jsonb(s)||'{"shipping_paid":4}',888,1 FROM sales_sale s WHERE id=1;
        UPDATE sales_sale SET shipping_paid=4,revision=3 WHERE id=1""")
    case.assertTrue(run())
    case.assertTrue(run())
    sale = Sale.objects.get(pk=1)
    case.assertEqual(sale.tax_amount, Decimal('2.09'))
    case.assertEqual(sale.effective_cmv, Decimal('5.75'))
    case.assertEqual(sale.contribution, Decimal('6.06'))
    case.assertEqual(sale.revision, 3)
    for model in (SaleTaxRevision, SaleCostRevision, SaleCorrection):
        case.assertEqual(model.objects.filter(company_id=1, sale=sale).count(), 1)
    case.assertEqual(SaleCostRevision.objects.get(pk=43).actor, sale.created_by)
    case.assertEqual(StockMovement.objects.filter(product_id=98000).count(), 2)
    previous = state.checkpoint
    src.execute("""INSERT INTO sales_salecostrevision VALUES
        (45,gen_random_uuid(),now(),'Inconsistente',3,0.75,2,'{"total":"5.75"}','{"total":"7"}',888,1);
        UPDATE sales_sale SET cmv_adjustment=3,revision=4 WHERE id=1""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertFalse(SaleCostRevision.objects.filter(pk=45).exists())
    sale.refresh_from_db()
    case.assertEqual(sale.effective_cmv, Decimal('5.75'))


def seed_receivable(src):
    src.execute("""INSERT INTO finance_financialaccount VALUES
        (80,'Conta CDC','Laboratório','BANK',100,'2026-01-01',true,now());
        INSERT INTO finance_financialtitle VALUES
        (81,gen_random_uuid(),'sale-1','RECEIVE','Venda 1','Teste','2026-01-03','2026-01-31',
         21,0,'PRINCIPAL',false,'','OPEN',now(),0,'sale','',80,888,NULL,1)""")


def receivable(case, src, state, run):
    from apps.finance.models import FinancialAccount, FinancialTitle, FinancialEntry
    from django.db.models import Sum
    from decimal import Decimal

    account = FinancialAccount.objects.get(pk=80, company_id=1)
    agro = FinancialAccount.objects.create(company_id=2, name=account.name, kind='BANK',
        opening_balance=300, opening_date=account.opening_date)
    title = FinancialTitle.objects.get(pk=81, company_id=1, sale_id=1)
    case.assertEqual(title.amount, title.sale.revenue)
    case.assertEqual(title.receipt_plan, [])

    def position():
        entries = FinancialEntry.objects.filter(account=account,company_id=1,operation__status='POSTED')
        return account.opening_balance + (entries.aggregate(total=Sum('amount'))['total'] or 0)

    src.execute("""INSERT INTO finance_financialoperation VALUES
        (82,gen_random_uuid(),'settle','SETTLEMENT','POSTED','2026-01-10','Parcial',10,1,0.25,10.75,now(),888,NULL,81);
        INSERT INTO finance_financialentry VALUES(83,10.75,80,82);
        UPDATE finance_financialtitle SET settled=10,revision=1 WHERE id=81""")
    case.assertTrue(run())
    case.assertTrue(run())
    title.refresh_from_db()
    case.assertEqual(title.settled,10)
    case.assertEqual(position(),Decimal('110.75'))
    src.execute("""INSERT INTO finance_financialoperation VALUES
        (84,gen_random_uuid(),'undo','REVERSAL','POSTED','2026-01-11','Estorno',0,0,0,10.75,now(),888,82,NULL);
        INSERT INTO finance_financialentry VALUES(85,-10.75,80,84);
        UPDATE finance_financialtitle SET settled=0,revision=2 WHERE id=81""")
    case.assertTrue(run())
    case.assertTrue(run())
    title.refresh_from_db()
    case.assertEqual(title.settled,0)
    case.assertEqual(position(),100)
    case.assertEqual(FinancialEntry.objects.filter(account=account).count(),2)
    case.assertFalse(FinancialEntry.objects.filter(account=agro).exists())
    src.execute("""INSERT INTO finance_financialaccount VALUES
        (90,'Reserva CDC','Laboratório','BANK',0,'2026-01-01',true,now());
        INSERT INTO finance_financialoperation VALUES
        (91,gen_random_uuid(),'transfer','TRANSFER','POSTED','2026-01-11','Entre contas',0,0,0,20,now(),888,NULL,NULL);
        INSERT INTO finance_financialentry VALUES(92,-20,80,91),(93,20,90,91)""")
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertEqual(position(),80)
    case.assertEqual(FinancialEntry.objects.get(account_id=90,company_id=1).amount,20)
    case.assertFalse(FinancialEntry.objects.filter(account=agro).exists())
    previous = state.checkpoint
    src.execute("""INSERT INTO finance_financialoperation VALUES
        (86,gen_random_uuid(),'wrong','SETTLEMENT','POSTED','2026-01-12','Inválida',5,0,0,5,now(),888,NULL,81);
        INSERT INTO finance_financialentry VALUES(87,4.99,80,86);
        UPDATE finance_financialtitle SET settled=5,revision=3 WHERE id=81""")
    case.assertFalse(run())
    title.refresh_from_db()
    case.assertEqual(title.settled,0)
    case.assertEqual(state.checkpoint,previous)
    case.assertEqual(position(),80)
    case.assertFalse(FinancialEntry.objects.filter(pk=87).exists())
    case.assertEqual(FinancialTitle.objects.filter(sale_id=1).count(),1)


def cancel(src):
    src.execute("""INSERT INTO inventory_stockoperation VALUES
        (99005,gen_random_uuid(),'c','SALE_RETURN','2026-01-04','Cancelamento',now(),888,99003);
        INSERT INTO inventory_stockmovement VALUES(99006,1,5,5,0,1,0,5,5,5,97001,98000,99005,5,0);
        UPDATE inventory_stockbalance SET quantity=1,value=5 WHERE id=97000;
        UPDATE products_product SET quantity=1,value=5 WHERE id=98000;
        UPDATE sales_sale SET status='CANCELLED',cancelled_by_id=888,cancelled_at=now(),
            return_operation_id=99005,cancellation_reason='Cancelamento',revision=2 WHERE id=1""")
