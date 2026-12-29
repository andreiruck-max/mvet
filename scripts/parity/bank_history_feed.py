"""Published bank comparisons only. No tokens, active connections, jobs or staging."""
ACCOUNT = 'integrations_blingbankaccount'
LINK = 'integrations_blingbanklink'
ENTRY = 'integrations_blingbankentry'
DAY = 'integrations_blingbankday'
BANK_HISTORY = {
    ACCOUNT: tuple('id external_id description connection_id'.split()),
    LINK: tuple('id start_date opening_balance automatic requested_through account_id actor_id external_id'.split()),
    ENTRY: tuple('id external_id date amount description counterparty notes source_type source_id deleted present checked_at link_id'.split()),
    DAY: tuple('id date checked_at link_id'.split()),
}
BANK_TARGETS = {table: 'lab_' + table for table in BANK_HISTORY}


def prepare_bank_history(cur):
    for source, target in BANK_TARGETS.items():
        cur.execute(f'CREATE TABLE {target} (LIKE {source} INCLUDING ALL)')
        cur.execute(f'ALTER TABLE {target} ADD COLUMN company_id bigint NOT NULL CHECK(company_id=1)')
        cur.execute(f"""CREATE TRIGGER lab_bank_lock BEFORE UPDATE OR DELETE ON {target}
                        FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")
    cur.execute(f'ALTER TABLE {BANK_TARGETS[ACCOUNT]} ADD CHECK(connection_id=1)')
    cur.execute(f"""ALTER TABLE {BANK_TARGETS[LINK]}
        ADD FOREIGN KEY(company_id,account_id) REFERENCES finance_financialaccount(company_id,id),
        ADD FOREIGN KEY(actor_id) REFERENCES auth_user(id),
        ADD FOREIGN KEY(external_id) REFERENCES {BANK_TARGETS[ACCOUNT]}(id) DEFERRABLE INITIALLY DEFERRED""")
    for child in (ENTRY, DAY):
        cur.execute(f"""ALTER TABLE {BANK_TARGETS[child]} ADD FOREIGN KEY(link_id)
                        REFERENCES {BANK_TARGETS[LINK]}(id) DEFERRABLE INITIALLY DEFERRED""")
