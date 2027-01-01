"""Opening imports and inventory evidence must never post inventory twice."""
from datetime import date

from django.db import IntegrityError, transaction

from apps.inventory.models import InventoryReconciliation, OpeningImport, StockBalance, StockMovement


def snapshot(src, pk, version):
    import json
    from apps.inventory.services import _fingerprint
    data = dict(day='2026-01-01',version=version,author='synthetic',summary=[],detail=[],
                positive='0',losses='0',net='0',deposits={},generated='2026-01-02T12:00:00+00:00')
    src.execute('INSERT INTO inventory_inventorysnapshot VALUES(%s,%s,%s,%s,%s,%s,888)',
                (pk,data['day'],version,data['generated'],json.dumps(data),_fingerprint(data)))


def seed(src):
    snapshot(src, 901, 1)
    src.execute("""INSERT INTO inventory_openingimport VALUES
        (301, repeat('a',64), now(), '{"rows":1}', 888);
        INSERT INTO inventory_inventoryreconciliation VALUES
        (302, '2026-01-01', repeat('b',64), now(), '{"mode":"historical"}', 888)""")


def exercise(case, src, state, run):
    from apps.inventory.models import InventorySnapshot
    original = InventorySnapshot.objects.get(source_id=901,company_id=1,legacy=True)
    local_snapshot = InventorySnapshot.objects.create(company_id=2,legacy=False,version=1,day=original.day,
        generated=original.generated,payload={},digest='a'*64,actor=original.actor)
    snapshot(src,local_snapshot.pk,2)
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
    case.assertEqual(InventorySnapshot.objects.filter(company_id=1,legacy=True).count(),2)
    case.assertEqual(InventorySnapshot.objects.get(source_id=local_snapshot.pk).version,2)
    local_snapshot.refresh_from_db()
    case.assertEqual(local_snapshot.company_id,2)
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
