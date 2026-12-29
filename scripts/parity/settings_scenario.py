"""Simulate conflicting identifiers, historical grants and active source jobs."""
from django.db import connection, transaction, IntegrityError
from apps.accounts.models import AccessPolicy, UserCompanyAccess
from apps.core.models import Company, DashboardPreference
from apps.integrations.models import BlingBankRun, BlingSchedule, BlingConnection
from .bank_history_scenario import seed as seed_bank


def seed(src):
    seed_bank(src)
    src.execute("""INSERT INTO core_company VALUES(1,'Empresa histórica','2026-01-01',12,now(),97001,40);
        INSERT INTO accounts_accesspolicy VALUES(1,'{"core.pay_titles":true}',2,now(),888);
        INSERT INTO core_dashboardpreference VALUES(1,'["cash"]',888);
        INSERT INTO integrations_blingbankrun VALUES
        (1,'2026-01-01','2026-01-02','RUNNING','R',1,1,now(),now(),NULL,'',888,502);
        INSERT INTO integrations_blingschedule VALUES
        (1,'SALE',true,2,5,1,now(),NULL,NULL,NULL,'{}','',0,0,888)""")


def exercise(case, src, state, run):
    def operational():
        return [list(model.objects.order_by('pk').values()) for model in (
            Company, DashboardPreference, AccessPolicy, UserCompanyAccess, BlingSchedule, BlingBankRun, BlingConnection)]

    case.assertFalse(Company.objects.filter(name='Empresa histórica').exists())
    case.assertFalse(AccessPolicy.objects.filter(rules__has_key='core.pay_titles').exists())
    case.assertFalse(BlingBankRun.objects.exists())
    case.assertFalse(BlingSchedule.objects.filter(enabled=True).exists())
    before = operational()
    with connection.cursor() as cur:
        cur.execute("""SELECT p.rules->>'core.pay_titles', u.is_active, s.enabled
            FROM lab_accounts_accesspolicy p JOIN auth_user u ON p.user_id=u.id
            JOIN lab_integrations_blingschedule s ON s.actor_id=u.id""")
        case.assertEqual(cur.fetchall(), [('true',False,True)])
        with case.assertRaises(IntegrityError), transaction.atomic():
            cur.execute('DELETE FROM lab_accounts_accesspolicy')
    src.execute("""UPDATE core_company SET minimum_margin=15;
        DELETE FROM core_dashboardpreference;
        UPDATE accounts_accesspolicy SET rules='{}',revision=3;
        UPDATE integrations_blingbankrun SET status='DONE',finished_at=now();
        UPDATE integrations_blingschedule SET cursor='{"page":3}',revision=2""")
    case.assertTrue(run())
    case.assertTrue(run())
    previous = state.checkpoint
    src.execute("""DELETE FROM accounts_accesspolicy;
        UPDATE integrations_blingschedule SET actor_id=999999""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    with connection.cursor() as cur:
        cur.execute("""SELECT c.minimum_margin,p.revision,b.status,s.cursor->>'page',
            (SELECT count(*) FROM lab_core_dashboardpreference)
            FROM lab_core_company c,lab_accounts_accesspolicy p,lab_integrations_blingbankrun b,
                 lab_integrations_blingschedule s""")
        case.assertEqual(cur.fetchall(), [(15,3,'DONE','3',0)])
    case.assertEqual(operational(),before)
    # A newly published table must block processing even if it has no rows.
    from apps.core.transition import TransitionFailure
    from .coverage_schema import contracts
    from .publication import check_publication, EXCLUDED
    for name in sorted(EXCLUDED):
        src.execute(f'CREATE TABLE {name}(id bigint PRIMARY KEY)')
        src.execute(f'ALTER TABLE {name} REPLICA IDENTITY FULL')
        src.execute(f'ALTER PUBLICATION lab_pub ADD TABLE {name}')
        with case.assertRaises(TransitionFailure):
            check_publication(src, contracts(), previous)
        src.execute(f'ALTER PUBLICATION lab_pub DROP TABLE {name}')
    src.execute("ALTER PUBLICATION lab_pub SET (publish='insert,update')")
    with case.assertRaises(TransitionFailure):
        check_publication(src, contracts(), previous)
    src.execute("ALTER PUBLICATION lab_pub SET (publish='insert,update,delete')")
    check_publication(src, contracts(), previous)
