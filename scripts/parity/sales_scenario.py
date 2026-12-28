"""Disposable source for historical and live sales with full row images."""
from django.db import connection
from apps.sales.models import Sale, SaleConsumption
from apps.inventory.models import StockBalance
from .sales_feed import SALES, prepare_sales, snapshot_sales
from .channel_feed import apply_channel, CHANNEL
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
                WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped AND attname<>'company_id'
                ORDER BY attnum""", (table,))
            types = dict(cur.fetchall())
        if tuple(types) != fields:
            raise ValueError((table,tuple(types)))
        definitions = ','.join(f'{f} {types[f]}' for f in fields)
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
    apply_channel(CHANNEL,None,copy.execute('SELECT * FROM sales_saleschannel').fetchone(),pos)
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
    src.execute("""INSERT INTO inventory_stockoperation VALUES
        (99005,gen_random_uuid(),'c','SALE_RETURN','2026-01-04','Cancelamento',now(),888,99003);
        INSERT INTO inventory_stockmovement VALUES(99006,1,5,5,0,1,0,5,5,5,97001,98000,99005,5,0);
        UPDATE inventory_stockbalance SET quantity=1,value=5 WHERE id=97000;
        UPDATE products_product SET quantity=1,value=5 WHERE id=98000;
        UPDATE sales_sale SET status='CANCELLED',cancelled_by_id=888,cancelled_at=now(),
            return_operation_id=99005,cancellation_reason='Cancelamento',revision=2 WHERE id=1""")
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
