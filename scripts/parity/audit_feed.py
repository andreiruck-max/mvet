"""Provenance for the shared, append-only audit trail of the disposable rehearsal."""
from apps.core.transition import TransitionFailure

AUDIT = 'core_auditlog'
FIELDS = ('id', 'occurred_at', 'entity', 'entity_id', 'operation', 'before', 'after', 'actor_id')


def prepare_audit(cur):
    cur.execute("""CREATE TABLE lab_audit_origin (
        source_db text NOT NULL, source_id bigint NOT NULL, source_actor bigint NOT NULL,
        target_id bigint NOT NULL UNIQUE REFERENCES core_auditlog(id),
        position pg_lsn NOT NULL, PRIMARY KEY (source_db,source_id),
        FOREIGN KEY (source_db,source_actor) REFERENCES lab_actor(source_db,source_id))""")
    cur.execute("""CREATE TRIGGER lab_audit_lock BEFORE UPDATE OR DELETE ON core_auditlog
                   FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")


def reserve_ids(cur, highest):
    if highest is None:
        return
    # Under the same table lock as the import. Local IDs start beyond the batch.
    cur.execute("""SELECT setval(pg_get_serial_sequence('core_auditlog','id'),
        greatest(%s,(SELECT max(id) FROM core_auditlog),
                 nextval(pg_get_serial_sequence('core_auditlog','id'))))""", (highest,))


def append_audit(cur, database, position, source_actor, row):
    # Local logs may already occupy legacy IDs. Only remap the audit row itself.
    source_id = row[0]
    cur.execute("""INSERT INTO core_auditlog
        (id,occurred_at,entity,entity_id,operation,before,after,actor_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING RETURNING id""", row)
    target = cur.fetchone()
    if not target:
        cur.execute("""INSERT INTO core_auditlog
            (occurred_at,entity,entity_id,operation,before,after,actor_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""", row[1:])
        target = cur.fetchone()
    cur.execute("""INSERT INTO lab_audit_origin VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING""", (database, source_id, source_actor, target[0], position))
    if not cur.rowcount:
        raise TransitionFailure('conflict', position, 1)
    cur.execute('INSERT INTO lab_imported VALUES (%s,%s)', (AUDIT, target[0]))


def verify_audit(cur, database, position, rows):
    cur.execute("""SELECT m.source_id,a.occurred_at,a.entity,a.entity_id,a.operation,
                          a.before::text,a.after::text,m.source_actor
                   FROM lab_audit_origin m
                   JOIN lab_actor u ON u.source_db=m.source_db AND u.source_id=m.source_actor
                   JOIN core_auditlog a ON a.id=m.target_id AND a.actor_id=u.target_id
                   JOIN lab_imported i ON i.relation='core_auditlog' AND i.id=a.id
                   WHERE m.source_db=%s ORDER BY m.source_id""", (database,))
    if cur.fetchall() != rows:
        raise TransitionFailure('integrity', position)
