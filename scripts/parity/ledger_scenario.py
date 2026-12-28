"""Synthetic source with an opening, sale and exact reversal."""
from django.contrib.auth import get_user_model
from django.db import connection, transaction, ProgrammingError
from apps.inventory.models import StockOperation, StockMovement, StockBalance
from apps.core.models import TransitionIncident
from .ledger_feed import LEDGER, append, prepare_ledger, approve_actor, verify_ledger


def seed(src):
    src.execute("""CREATE TABLE inventory_stockoperation(id bigint PRIMARY KEY,key uuid UNIQUE,
        fingerprint varchar(64),kind varchar(20),date date,reason varchar(500),created_at timestamptz,
        actor_id bigint,reversal_of_id bigint UNIQUE REFERENCES inventory_stockoperation);
        CREATE TABLE inventory_stockmovement(id bigint PRIMARY KEY,quantity numeric(18,4),
        value numeric(24,6),unit_cost numeric(24,6),before_quantity numeric(18,4),after_quantity numeric(18,4),
        before_value numeric(24,6),after_value numeric(24,6),before_average numeric(24,6),after_average numeric(24,6),
        location_id bigint REFERENCES inventory_stocklocation,product_id bigint REFERENCES products_product,
        operation_id bigint REFERENCES inventory_stockoperation,before_local_average numeric(24,6),cost_variance numeric(24,6));
        CREATE TABLE sales_sale(id bigint PRIMARY KEY,stock_operation_id bigint UNIQUE REFERENCES inventory_stockoperation,
            cmv numeric(24,6));
        CREATE TABLE sales_saleitem(id bigint PRIMARY KEY, sale_id bigint REFERENCES sales_sale,
            quantity numeric(18,4),unit_cost numeric(24,6),cmv numeric(24,6));
        CREATE TABLE sales_saleconsumption(id bigint PRIMARY KEY,item_id bigint REFERENCES sales_saleitem,
            movement_id bigint UNIQUE REFERENCES inventory_stockmovement);
        ALTER TABLE inventory_stockoperation REPLICA IDENTITY FULL;
        ALTER TABLE inventory_stockmovement REPLICA IDENTITY FULL;
        ALTER PUBLICATION lab_pub ADD TABLE inventory_stockoperation,inventory_stockmovement;
        INSERT INTO inventory_stockoperation VALUES(99001,gen_random_uuid(),'a','OPENING','2026-01-01','Inicial',now(),888,NULL);
        INSERT INTO inventory_stockmovement VALUES(99002,1,5,5,0,1,0,5,0,5,97001,98000,99001,NULL,0)""")


def snapshot(copy, pos):
    prepare_ledger()
    users = get_user_model().objects
    admin = users.create_superuser('ledger-authorizer', password=None)
    actor = users.create_user('historical-actor', is_active=False)
    approve_actor(admin, copy.info.dbname, 888, actor)
    for table, columns in LEDGER.items():
        for row in copy.execute(f"SELECT {','.join(columns)} FROM {table} ORDER BY id"):
            append(table, None, row, copy.info.dbname, pos)
    with connection.cursor() as cur:
        verify_ledger(cur, pos)


def exercise(case, src, state, run, *, invalid=False):
    src.execute("""INSERT INTO inventory_stockoperation VALUES
        (99003,gen_random_uuid(),'b','SALE_OUT','2026-01-03','Venda',now(),888,NULL);
        INSERT INTO inventory_stockmovement VALUES(99004,-1,-5,5,1,0,5,0,5,5,97001,98000,99003,5,0);
        INSERT INTO sales_sale VALUES(1,99003,5);
        INSERT INTO sales_saleitem VALUES(10,1,1,5,5);
        INSERT INTO sales_saleconsumption VALUES(11,10,99004);
        UPDATE inventory_stockbalance SET quantity=0,value=0 WHERE id=97000;
        UPDATE products_product SET quantity=0,value=0 WHERE id=98000""")
    case.assertTrue(run())
    case.assertTrue(run())
    sale = StockMovement.objects.get(pk=99004, company_id=1)
    case.assertEqual((sale.local_before_quantity, sale.owner_before_value, sale.owner_after_value), (1,5,0))
    case.assertFalse(sale.operation.actor.is_active)
    case.assertEqual(StockBalance.objects.get(pk=97000).quantity, 0)
    if invalid:
        previous = state.checkpoint
        src.execute("""INSERT INTO inventory_stockoperation VALUES
            (99005,gen_random_uuid(),'c','REVERSAL','2026-01-04','Estorno',now(),888,99003);
            INSERT INTO inventory_stockmovement VALUES(99006,1,6,6,0,1,0,6,5,6,97001,98000,99005,5,0);
            UPDATE inventory_stockbalance SET quantity=1,value=6,average_cost=6 WHERE id=97000;
            UPDATE products_product SET quantity=1,value=6,average_cost=6 WHERE id=98000""")
        case.assertFalse(run())
        case.assertEqual(state.checkpoint, previous)
        case.assertFalse(StockOperation.objects.filter(pk=99005).exists())
        case.assertEqual(StockBalance.objects.get(pk=97000).value, 0)
        case.assertEqual(TransitionIncident.objects.get().reason, 'integrity')
        return
    src.execute("""INSERT INTO inventory_stockoperation VALUES
        (99005,gen_random_uuid(),'c','REVERSAL','2026-01-04','Estorno',now(),888,99003);
        INSERT INTO inventory_stockmovement VALUES(99006,1,5,5,0,1,0,5,5,5,97001,98000,99005,5,0);
        UPDATE inventory_stockbalance SET quantity=1,value=5 WHERE id=97000;
        UPDATE products_product SET quantity=1,value=5 WHERE id=98000""")
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertEqual(StockOperation.objects.get(pk=99005).reversal_of_id, 99003)
    case.assertEqual(StockMovement.objects.filter(product_id=98000).count(), 3)
    case.assertEqual(StockBalance.objects.get(pk=97000).value, 5)
    case.assertEqual(state.inserted, 4)
    with case.assertRaisesMessage(ProgrammingError, 'Immutable inventory ledger'), transaction.atomic():
        StockMovement.objects.filter(pk=99004).update(value=0)
    previous = state.checkpoint
    src.execute("""UPDATE sales_saleitem SET cmv=4,unit_cost=4;
        INSERT INTO sales_saleitem VALUES(20,1,1,1,1)""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    src.execute("DELETE FROM sales_saleitem WHERE id=20; UPDATE sales_saleitem SET cmv=5,unit_cost=5")
    case.assertTrue(run())
    src.execute("UPDATE sales_saleconsumption SET movement_id=99006")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    src.execute("UPDATE sales_saleconsumption SET movement_id=99004")
    case.assertTrue(run())
    src.execute('UPDATE sales_sale SET cmv=6')
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertEqual(TransitionIncident.objects.latest('pk').reason, 'integrity')
    src.execute('UPDATE sales_sale SET cmv=5')
    case.assertTrue(run())
    src.execute("""UPDATE inventory_stockbalance SET quantity=2,value=10 WHERE id=97000;
        UPDATE products_product SET quantity=2,value=10 WHERE id=98000""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertEqual(StockBalance.objects.get(pk=97000).value, 5)
    case.assertEqual(TransitionIncident.objects.latest('pk').reason, 'integrity')
