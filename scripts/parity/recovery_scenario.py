"""Reopen a cancelled sale without replacing its original item consumption."""
from apps.inventory.models import StockBalance, StockMovement
from apps.sales.models import Sale, SaleRecovery
from .sales_scenario import cancel


def restore(src, *, fees=4):
    src.execute(f"""INSERT INTO inventory_stockoperation VALUES
        (99007,gen_random_uuid(),'restore','SALE_OUT','2026-01-05','Recuperação',now(),888,99005);
        INSERT INTO inventory_stockmovement VALUES(99008,-1,-5,5,1,0,5,0,5,5,97001,98000,99007,5,0);
        UPDATE inventory_stockbalance SET quantity=0,value=0 WHERE id=97000;
        UPDATE products_product SET quantity=0,value=0 WHERE id=98000;
        INSERT INTO sales_salerecovery VALUES
        (44,gen_random_uuid(),now(),'Correção',2,(SELECT fees FROM sales_sale WHERE id=1),{fees},
         '{{"reason":"Cancelamento"}}',888,99003,99007,99005,1);
        UPDATE sales_sale SET status='CONFIRMED',cancelled_by_id=NULL,cancelled_at=NULL,
            return_operation_id=NULL,cancellation_reason='',revision=3,fees=4,stock_operation_id=99007 WHERE id=1""")


def exercise(case, src, state, run, mode):
    if mode != 'snapshot':
        cancel(src)
        case.assertTrue(run())
        case.assertEqual(StockBalance.objects.get(pk=97000).quantity, 1)
        previous = state.checkpoint
        if mode == 'invalid':
            restore(src, fees=9)
            case.assertFalse(run())
            case.assertEqual(state.checkpoint, previous)
            case.assertEqual(Sale.objects.get(pk=1).status, 'CANCELLED')
            case.assertFalse(SaleRecovery.objects.exists())
            case.assertFalse(StockMovement.objects.filter(operation_id=99007).exists())
            return
        restore(src)
    case.assertTrue(run())
    case.assertTrue(run())
    sale = Sale.objects.get(pk=1)
    case.assertEqual((sale.status, sale.fees, sale.cmv), ('CONFIRMED',4,5))
    case.assertEqual(SaleRecovery.objects.get().recovery_operation_id, sale.stock_operation_id)
    case.assertEqual(StockBalance.objects.get(pk=97000).quantity, 0)
    case.assertEqual(StockMovement.objects.filter(operation_id=99007).count(), 1)
    previous = state.checkpoint
    src.execute("UPDATE sales_salerecovery SET after_fees=9")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertEqual(SaleRecovery.objects.get().after_fees, 4)
