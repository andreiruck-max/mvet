"""Opening imports and inventory evidence must never post inventory twice."""
from datetime import date

from django.db import IntegrityError, transaction

from apps.inventory.models import InventoryReconciliation, OpeningImport, StockBalance, StockMovement


def seed(src):
    src.execute("""INSERT INTO inventory_openingimport VALUES
        (301, repeat('a',64), now(), '{"rows":1}', 888);
        INSERT INTO inventory_inventoryreconciliation VALUES
        (302, '2026-01-01', repeat('b',64), now(), '{"mode":"historical"}', 888)""")


def exercise(case, src, state, run):
    opening = OpeningImport.objects.get(pk=301, company_id=1)
    case.assertEqual(opening.report, {'rows': 1})
    case.assertFalse(opening.actor.is_active)
    history = InventoryReconciliation.objects.get(pk=302, company_id=1)
    case.assertEqual(history.actor_id, opening.actor_id)
    case.assertEqual(history.report, {'mode': 'historical'})
    local = InventoryReconciliation.objects.create(company_id=2, digest='c'*64,
        base_date=date(2026, 1, 2), actor=opening.actor, report={'local': True})
    balances = list(StockBalance.objects.order_by('pk').values())
    movements = list(StockMovement.objects.order_by('pk').values())
    src.execute("""INSERT INTO inventory_inventoryreconciliation VALUES
        (305, '2026-01-02', repeat('c',64), now(), '{"mode":"current"}', 888)""")
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertEqual(InventoryReconciliation.objects.get(pk=305, company_id=1).report, {'mode':'current'})
    case.assertEqual(InventoryReconciliation.objects.filter(digest='c'*64).count(), 2)
    with case.assertRaises(IntegrityError), transaction.atomic():
        OpeningImport.objects.filter(pk=301).update(report={})
    previous = state.checkpoint
    src.execute("""INSERT INTO inventory_openingimport VALUES
        (306, repeat('d',64), now(), '{}', 888);
        DELETE FROM inventory_inventoryreconciliation WHERE id=302""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertFalse(OpeningImport.objects.filter(pk=306).exists())
    local.refresh_from_db()
    case.assertEqual(local.report, {'local': True})
    case.assertEqual(list(StockBalance.objects.order_by('pk').values()), balances)
    case.assertEqual(list(StockMovement.objects.order_by('pk').values()), movements)
