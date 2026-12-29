"""Synthetic snapshot, updates, deletion and isolated user identities."""
from django.db import connection, transaction, IntegrityError
from apps.notifications.models import AlertConfiguration, BackupEvidence, Notification, NotificationPreference, NotificationRead


def seed(src):
    src.execute("""INSERT INTO notifications_notification VALUES
        (901,'STOCK',98000,'Histórico','Sintético','WARNING',repeat('a',64),1,true,now(),now(),NULL);
        INSERT INTO notifications_notificationread VALUES(902,1,now(),901,888);
        INSERT INTO notifications_notificationpreference VALUES(903,'STOCK',false,888);
        INSERT INTO notifications_alertconfiguration VALUES(1,true,true,true,5,true,18,now(),now());
        INSERT INTO notifications_backupevidence VALUES(904,now(),true,101,repeat('b',64))""")


def exercise(case, src, state, run):
    def live():
        return [list(model.objects.order_by('pk').values()) for model in
                (Notification, NotificationRead, NotificationPreference, AlertConfiguration, BackupEvidence)]

    for owner in (1,2):
        Notification.objects.create(id=900+owner, company_id=owner, kind='STOCK', entity_id=98000,
            title='Local', description='Preservada', severity='INFO', fingerprint='x'*64)
    baseline = live()
    with connection.cursor() as cur:
        cur.execute("""SELECT a.title,u.is_active,p.enabled FROM lab_notifications_notification a
            JOIN lab_notifications_notificationread r ON r.notification_id=a.id
            JOIN lab_notifications_notificationpreference p ON p.user_id=r.user_id
            JOIN auth_user u ON u.id=p.user_id WHERE a.company_id=1""")
        case.assertEqual(cur.fetchall(), [('Histórico',False,False)])
        with case.assertRaises(IntegrityError), transaction.atomic():
            cur.execute('DELETE FROM lab_notifications_notificationread')
    src.execute("""UPDATE notifications_notification SET revision=2, title='Revisado';
        UPDATE notifications_notificationread SET revision=2;
        DELETE FROM notifications_notificationpreference;
        UPDATE notifications_alertconfiguration SET due_days=8;
        INSERT INTO notifications_backupevidence VALUES(905,now(),false,0,'')""")
    case.assertTrue(run())
    case.assertTrue(run())
    with connection.cursor() as cur:
        cur.execute("""SELECT title,revision FROM lab_notifications_notification""")
        case.assertEqual(cur.fetchall(), [('Revisado',2)])
        cur.execute("""SELECT due_days,(SELECT count(*) FROM lab_notifications_backupevidence),
            (SELECT count(*) FROM lab_notifications_notificationpreference)
            FROM lab_notifications_alertconfiguration""")
        case.assertEqual(cur.fetchone(), (8,2,0))
    src.execute("""DELETE FROM notifications_notificationread;
        DELETE FROM notifications_notification""")
    case.assertTrue(run())
    previous = state.checkpoint
    src.execute("""UPDATE notifications_alertconfiguration SET due_days=9;
        INSERT INTO notifications_notificationread VALUES(906,1,now(),901,888)""")
    case.assertFalse(run())
    case.assertEqual(state.checkpoint, previous)
    with connection.cursor() as cur:
        cur.execute('SELECT due_days FROM lab_notifications_alertconfiguration')
        case.assertEqual(cur.fetchone(), (8,))
        cur.execute('SELECT count(*) FROM lab_notifications_notification')
        case.assertEqual(cur.fetchone(), (0,))
    case.assertEqual(live(), baseline)
