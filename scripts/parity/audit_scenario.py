"""Colliding synthetic audit IDs must retain both histories."""
from django.contrib.auth import get_user_model
from django.db import connection, IntegrityError, transaction
from apps.core.models import AuditLog, TransitionIncident


def local_history():
    actor = get_user_model().objects.create(username='local-reader')
    AuditLog.objects.create(pk=901, actor=actor, entity='core.Company', entity_id='2',
                            operation='local', after={'company': 2})


def seed(src):
    src.execute("""INSERT INTO core_auditlog VALUES
        (901,'2026-01-03T12:01:02.123456Z','sales.Sale','1','historical',
         '{"previous":null}','{"items":[1,2],"amount":"21.00"}',888),
        (902,'2026-01-03T12:02:00Z','sales.Sale','1','confirmed','{}','{}',888)""")


def exercise(case, src, state, run):
    local = AuditLog.objects.get(pk=901)
    historical = AuditLog.objects.get(operation='historical')
    case.assertEqual(local.actor.username, 'local-reader')
    case.assertEqual(local.after, {'company': 2})
    case.assertNotEqual(historical.pk, local.pk)
    case.assertEqual(historical.occurred_at.microsecond, 123456)
    case.assertEqual(historical.after, {'items': [1,2], 'amount': '21.00'})
    case.assertEqual(historical.before, {'previous': None})
    case.assertEqual(historical.actor.username, 'historical-actor')
    case.assertFalse(historical.actor.is_active)
    case.assertEqual(AuditLog.objects.get(pk=902).operation, 'confirmed')
    with connection.cursor() as cur:
        cur.execute('SELECT source_id,source_actor FROM lab_audit_origin WHERE target_id=%s', (historical.pk,))
        case.assertEqual(cur.fetchone(), (901,888))
    with case.assertRaises(IntegrityError), transaction.atomic():
        AuditLog.objects.filter(pk=historical.pk).update(operation='modified')
    with case.assertRaises(IntegrityError), transaction.atomic():
        AuditLog.objects.filter(pk=historical.pk).delete()

    src.execute("""UPDATE products_product SET name='Produto CDC' WHERE id=98000;
        INSERT INTO core_auditlog VALUES
        (903,now(),'products.Product','98000','rename','{"name":"Revisado"}','{"name":"Produto CDC"}',888)""")
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertEqual(AuditLog.objects.get(operation='rename').entity_id, '98000')
    local_event = AuditLog.objects.create(actor=local.actor,entity='core.Company',entity_id='2',operation='local-2')
    case.assertGreater(local_event.pk, AuditLog.objects.get(operation='rename').pk)
    previous = state.checkpoint
    src.execute("""UPDATE products_product SET name='Atualização pendente' WHERE id=98000;
        INSERT INTO core_auditlog VALUES(904,now(),'products.Product','98000','unmapped','{}','{}',999)""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertEqual(TransitionIncident.objects.latest('pk').reason, 'conflict')
    case.assertFalse(AuditLog.objects.filter(operation='unmapped').exists())
    from apps.products.models import Product
    case.assertEqual(Product.objects.get(pk=98000).name, 'Produto CDC')
    case.assertEqual(AuditLog.objects.get(pk=901).after, {'company': 2})

    from .ledger_feed import approve_actor
    users = get_user_model().objects
    mapped = users.create_user('historical-second', is_active=False)
    approve_actor(users.get(username='ledger-authorizer'), src.info.dbname, 999, mapped)
    case.assertTrue(run())
    case.assertTrue(run())
    case.assertFalse(state.failed)
    case.assertNotEqual(state.checkpoint, previous)
    case.assertEqual(Product.objects.get(pk=98000).name, 'Atualização pendente')
    case.assertEqual(AuditLog.objects.get(operation='unmapped').actor_id, mapped.pk)
    case.assertEqual(AuditLog.objects.get(pk=local_event.pk).operation, 'local-2')
    previous = state.checkpoint
    src.execute("DELETE FROM core_auditlog WHERE id=901")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    case.assertTrue(AuditLog.objects.filter(pk=historical.pk, operation='historical').exists())
