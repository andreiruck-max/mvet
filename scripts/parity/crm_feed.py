"""Historical CRM contracts. Keep imported automation settings outside the scheduler."""
from apps.core.transition import TransitionFailure

CONTACT = 'crm_contact'
REQUEST = 'crm_inactivationrequest'
HISTORY = ('crm_interaction', 'crm_contactevent', 'crm_firstcontactrelease')
BATCH = 'crm_importbatch'
ARCHIVES = {BATCH: 'lab_crm_batch', 'crm_intakesettings': 'lab_crm_intake', 'crm_recurrencerule': 'lab_crm_rules'}
CRM = {
    CONTACT: tuple("""id name phone email city uf company segment origin kind notes commercial_info
        state next_date next_reason last_at last_result created_at updated_at revision owner_id
        awaiting_first_release""".split()),
    'crm_interaction': tuple("""id key occurred_at created_at channel kind sent received read_state result
        internal_note next_date next_reason rule_days manual_date actor_id contact_id""".split()),
    'crm_contactevent': tuple('id created_at action note before after actor_id contact_id'.split()),
    'crm_firstcontactrelease': tuple('id day created_at contact_id owner_id triggered_by_id'.split()),
    REQUEST: tuple('id reason justification created_at decision decided_at decision_note actor_id contact_id decided_by_id'.split()),
    'crm_importbatch': tuple('id first_date rows created_at committed_at report actor_id owner_id'.split()),
    'crm_intakesettings': tuple('id daily_limit paused starts_on revision'.split()),
    'crm_recurrencerule': tuple('id result days allow_manual'.split()),
}


def owner_column(table):
    return 'owning_company_id' if table in CRM or table in ARCHIVES.values() else 'company_id'


def verify_crm(cur, position):
    cur.execute("""SELECT c.id FROM crm_contact c
        WHERE c.owning_company_id=1 AND c.id IN (SELECT id FROM lab_imported WHERE relation='crm_contact')
          AND ((c.state='APPROVAL') IS DISTINCT FROM EXISTS(
              SELECT FROM crm_inactivationrequest r WHERE r.contact_id=c.id
                  AND r.owning_company_id=1 AND r.decision='PENDING')
            OR (c.awaiting_first_release AND EXISTS(
              SELECT FROM crm_firstcontactrelease f WHERE f.contact_id=c.id)))
        LIMIT 1""")
    if cur.fetchone():
        raise TransitionFailure('integrity', position)


def archive_batch(cur, old, new, position):
    # UUID batches must never appear as actionable imports in the destination.
    fields = CRM[BATCH]
    if old:
        cur.execute('SELECT 1 FROM lab_crm_batch WHERE owning_company_id=1 AND ' +
                    ' AND '.join(f'{f} IS NOT DISTINCT FROM %s' for f in fields) + ' FOR UPDATE', old)
        if not cur.fetchone() or (new and old[0] != new[0]):
            raise TransitionFailure('conflict', position, 1)
        cur.execute('DELETE FROM lab_crm_batch WHERE id=%s', (old[0],))
    if new:
        cur.execute(f"INSERT INTO lab_crm_batch ({','.join(fields)},owning_company_id) "
                    f"VALUES ({','.join(['%s']*len(fields))},1) ON CONFLICT DO NOTHING", new)
        if not cur.rowcount:
            raise TransitionFailure('conflict', position, 1)
    return 'inserted' if not old else 'updated' if new else 'deleted'
