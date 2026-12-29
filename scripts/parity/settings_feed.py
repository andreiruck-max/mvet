"""Keep source configuration as evidence. Do not grant access or enqueue jobs."""
from .bank_history_feed import BANK_TARGETS, LINK

COMPANY = 'core_company'
ACCESS = 'accounts_accesspolicy'
DASHBOARD = 'core_dashboardpreference'
BANK_RUN = 'integrations_blingbankrun'
SCHEDULE = 'integrations_blingschedule'
NEW_COMPANY_FIELDS = ('active', 'cnpj', 'revision', 'trade_name', 'purchase_credit_policy')
SETTINGS_HISTORY = {
    COMPANY: tuple('id name cutover_date minimum_margin updated_at default_stock_location_id default_markup'.split()),
    ACCESS: tuple('id rules revision updated_at user_id'.split()),
    DASHBOARD: tuple('id card_order user_id'.split()),
    BANK_RUN: tuple('id start end status phase page attempts next_attempt created_at finished_at message actor_id link_id'.split()),
    SCHEDULE: tuple("""id kind enabled interval_hours lookback_days revision next_run_at last_started_at
        last_finished_at last_worker_seen cursor message processed errors actor_id""".split()),
}
SETTINGS_TARGETS = {table: 'lab_' + table for table in SETTINGS_HISTORY}


def prepare_settings(cur):
    for source, target in SETTINGS_TARGETS.items():
        cur.execute(f'CREATE TABLE {target} (LIKE {source} INCLUDING ALL)')
        if source == COMPANY:
            for column in NEW_COMPANY_FIELDS:
                cur.execute(f'ALTER TABLE {target} DROP COLUMN {column}')
            cur.execute(f"""ALTER TABLE {target} ADD CHECK(id=1),
                ADD FOREIGN KEY(default_stock_location_id) REFERENCES inventory_stocklocation(id)""")
        if source not in (SCHEDULE, DASHBOARD):
            cur.execute(f'ALTER TABLE {target} ADD COLUMN company_id bigint NOT NULL')
        cur.execute(f'ALTER TABLE {target} ADD CHECK(company_id=1)')
        if source == BANK_RUN:
            cur.execute(f'ALTER TABLE {target} ADD FOREIGN KEY(link_id) REFERENCES {BANK_TARGETS[LINK]}(id)')
        for field in ('actor_id','user_id'):
            if field in SETTINGS_HISTORY[source]:
                cur.execute(f'ALTER TABLE {target} ADD FOREIGN KEY({field}) REFERENCES auth_user(id)')
        cur.execute(f"""CREATE TRIGGER lab_settings_lock BEFORE UPDATE OR DELETE ON {target}
                        FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")
