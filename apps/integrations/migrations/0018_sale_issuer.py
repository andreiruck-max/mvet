from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('integrations', '0017_merge_purchase_issue'),
        ('sales', '0029_agro_sale_documents'),
    ]
    # 0016 enforces connection_id == company_id for both Bling connections.
    operations = [
        migrations.RunSQL(
            """ALTER TABLE integrations_invoiceimport ADD CONSTRAINT invoice_sale_issuer
               FOREIGN KEY (sale_id, connection_id) REFERENCES sales_sale (id, company_id)""",
            "ALTER TABLE integrations_invoiceimport DROP CONSTRAINT invoice_sale_issuer",
        ),
    ]
