"""Synthetic CRM history, opt-out and isolated import settings."""
from django.db import connection, transaction, IntegrityError
from apps.crm.models import Contact, ImportBatch, IntakeSettings, Interaction


def seed(src):
    src.execute("""INSERT INTO crm_contact VALUES
        (601,'Cliente CDC','','cdc@example.invalid','Cidade','PR','Fazenda teste','MILK','IMPORT',
         'LEAD','','','ACTIVE','2026-01-12','Retorno',NULL,'',now(),now(),0,888,false);
        INSERT INTO crm_firstcontactrelease VALUES(602,'2026-01-10',now(),601,888,888);
        INSERT INTO crm_intakesettings VALUES(1,123,false,'2026-01-10',1);
        INSERT INTO crm_recurrencerule VALUES(1,'NOT_NOW',30,true);
        INSERT INTO crm_importbatch VALUES(gen_random_uuid(),'2026-01-10','[{"row":1}]',now(),NULL,'[]',888,888)""")


def exercise(case, src, state, run):
    contact = Contact.objects.get(pk=601, owning_company_id=1)
    case.assertEqual(contact.company, 'Fazenda teste')
    case.assertEqual(contact.owner.username, 'historical-actor')
    case.assertFalse(contact.owner.is_active)
    case.assertEqual(contact.first_release.triggered_by_id, contact.owner_id)
    settings = list(IntakeSettings.objects.values())
    case.assertFalse(ImportBatch.objects.exists())
    src.execute("""UPDATE crm_importbatch SET committed_at=now(), report='[{"created":1}]';
        UPDATE crm_intakesettings SET daily_limit=124,revision=2;
        UPDATE crm_recurrencerule SET days=40;
        INSERT INTO crm_inactivationrequest VALUES
            (603,'NO_REPLY','Sem retorno',now(),'PENDING',NULL,'',888,601,NULL);
        UPDATE crm_contact SET state='APPROVAL',next_date=NULL,revision=1 WHERE id=601""")
    case.assertTrue(run())
    case.assertEqual(contact.requests.get().decision, 'PENDING')
    with connection.cursor() as cur:
        cur.execute("SELECT report->0->>'created' FROM lab_crm_batch")
        case.assertEqual(cur.fetchone(), ('1',))
        cur.execute('SELECT daily_limit FROM lab_crm_intake')
        case.assertEqual(cur.fetchone(), (124,))
    case.assertEqual(list(IntakeSettings.objects.values()), settings)
    case.assertFalse(ImportBatch.objects.exists())
    src.execute("""UPDATE crm_inactivationrequest SET decision='REJECTED',decided_at=now(),decided_by_id=888;
        UPDATE crm_contact SET state='ACTIVE',next_date='2026-01-15',revision=2 WHERE id=601""")
    case.assertTrue(run())
    src.execute("""INSERT INTO crm_interaction VALUES
        (604,gen_random_uuid(),now(),now(),'CALL','CONVERSATION','','Não contatar','UNKNOWN',
            'OPT_OUT','',NULL,'Bloqueado',NULL,false,888,601);
        UPDATE crm_contact SET state='DNC',next_date=NULL,last_at=now(),last_result='OPT_OUT',
            next_reason='Bloqueado',revision=3 WHERE id=601;
        INSERT INTO crm_contactevent VALUES
        (605,now(),'contato_registrado','','{"state":"ACTIVE"}','{"state":"DNC"}',888,601)""")
    case.assertTrue(run())
    case.assertTrue(run())
    contact.refresh_from_db()
    case.assertEqual(contact.state, 'DNC')
    case.assertIsNone(contact.next_date)
    case.assertEqual(contact.events.get().after, {'state':'DNC'})
    case.assertEqual(contact.interactions.get().result, 'OPT_OUT')
    case.assertEqual(contact.requests.get().decided_by_id, contact.owner_id)
    with case.assertRaises(IntegrityError), transaction.atomic():
        Contact.objects.filter(pk=601).update(state='INACTIVE')
    previous = state.checkpoint
    src.execute("""UPDATE crm_contact SET name='Rejeitado' WHERE id=601;
        DELETE FROM crm_interaction WHERE id=604""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    contact.refresh_from_db()
    case.assertEqual(contact.name, 'Cliente CDC')
    case.assertEqual(Interaction.objects.filter(contact=contact).count(), 1)
