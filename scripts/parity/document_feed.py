"""Source documents are historical evidence, never queued work in the target."""
INVOICE = 'integrations_invoiceimport'
PURCHASE_DOC = 'integrations_purchaseinvoiceimport'
ALIAS = 'integrations_productalias'
ISSUE = 'integrations_purchaseimportissue'
RUN = 'integrations_importrun'
CORRECTION = 'integrations_blingstockcorrection'
DEFAULTS = 'integrations_reviewdefaults'
DOCUMENTS = {
    INVOICE: tuple("""id external_id access_key number series issued_on source_status source fingerprint revision
        status error discrepancy created_at checked_at connection_id sale_id approved_source review_overrides""".split()),
    PURCHASE_DOC: tuple("""id external_id access_key number series issued_on source approved_source fingerprint
        revision error discrepancy checked_at connection_id purchase_id rejected review_overrides""".split()),
    ALIAS: tuple('id code unit connection_id product_id'.split()),
    ISSUE: tuple('id external_id message updated_at connection_id'.split()),
    RUN: tuple("""id start end page source_status processed errors has_more message created_at finished_at
        actor_id connection_id error_ids kind""".split()),
    CORRECTION: tuple('id key snapshot field direction reason status message created_at finished_at actor_id product_id'.split()),
    DEFAULTS: tuple('id full_store default_channel_id default_location_id full_channel_id full_location_id'.split()),
}
DOCUMENT_TARGETS = {table: 'lab_' + table for table in DOCUMENTS}
REFERENCES = {
    'sale_id': 'sales_sale', 'purchase_id': 'purchases_purchase', 'product_id': 'products_product',
    'actor_id': 'auth_user', 'default_channel_id': 'sales_saleschannel', 'full_channel_id': 'sales_saleschannel',
    'default_location_id': 'inventory_stocklocation', 'full_location_id': 'inventory_stocklocation',
}


def prepare_documents(cur):
    for source, target in DOCUMENT_TARGETS.items():
        fields = DOCUMENTS[source]
        cur.execute(f'CREATE TABLE {target} (LIKE {source} INCLUDING ALL)')
        if source != CORRECTION:
            cur.execute(f'ALTER TABLE {target} ADD COLUMN company_id bigint NOT NULL')
        cur.execute(f'ALTER TABLE {target} ADD CHECK(company_id=1)')
        if 'connection_id' in fields:
            cur.execute(f'ALTER TABLE {target} ADD CHECK(connection_id=1)')
        if source == PURCHASE_DOC:
            cur.execute(f"ALTER TABLE {target} ALTER COLUMN buyer_check SET DEFAULT 'UNKNOWN'")
        for column in REFERENCES.keys() & set(fields):
            cur.execute(f'ALTER TABLE {target} ADD FOREIGN KEY ({column}) REFERENCES {REFERENCES[column]}(id)')
        cur.execute(f"""CREATE TRIGGER lab_document_lock BEFORE UPDATE OR DELETE ON {target}
                        FOR EACH ROW EXECUTE FUNCTION lab_channel_guard()""")
