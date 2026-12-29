"""Preserve source alerts without changing live preferences, alerts or backup evidence."""
from apps.core.transition import TransitionFailure

ALERT = 'notifications_notification'
READ = 'notifications_notificationread'
PREFERENCE = 'notifications_notificationpreference'
CONFIG = 'notifications_alertconfiguration'
BACKUP = 'notifications_backupevidence'
NOTIFICATIONS = {
    ALERT: tuple('id kind entity_id title description severity fingerprint revision active created_at updated_at resolved_at'.split()),
    READ: tuple('id revision read_at notification_id user_id'.split()),
    PREFERENCE: tuple('id kind enabled user_id'.split()),
    CONFIG: tuple('id stock margin due due_days backup backup_hours backup_started_at last_refresh'.split()),
    BACKUP: tuple('id occurred_at success size_bytes sha256'.split()),
}
TARGETS = {table: 'lab_' + table for table in NOTIFICATIONS}


def prepare_notifications(cur):
    for source, target in TARGETS.items():
        cur.execute(f'CREATE TABLE {target} (LIKE {source} INCLUDING ALL)')
        if source in (CONFIG, BACKUP):
            cur.execute(f'ALTER TABLE {target} ADD COLUMN company_id bigint NOT NULL CHECK(company_id=1)')
        else:
            cur.execute(f'ALTER TABLE {target} ADD CHECK(company_id=1)')
        if source in (READ, PREFERENCE):
            cur.execute(f'ALTER TABLE {target} ADD FOREIGN KEY(user_id) REFERENCES auth_user(id)')
        cur.execute(f"""CREATE TRIGGER lab_alert_lock BEFORE UPDATE OR DELETE ON {target}
                        FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")
    cur.execute(f"""ALTER TABLE {TARGETS[READ]} ADD FOREIGN KEY(notification_id)
                    REFERENCES {TARGETS[ALERT]}(id) DEFERRABLE INITIALLY DEFERRED""")


def verify_notifications(cur, position):
    cur.execute(f"""SELECT 1 FROM {TARGETS[READ]} r
        LEFT JOIN {TARGETS[ALERT]} a ON a.id=r.notification_id
        WHERE a.id IS NULL OR r.revision>a.revision LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position, 1)
