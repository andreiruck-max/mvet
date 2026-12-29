"""Permit an audited sale-only cost without creating a partner obligation."""
from django.db import migrations


def guard(extra=''):
    return f"""
        CREATE OR REPLACE FUNCTION mvet_agro_commission_required() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM commissions_agroplan WHERE sale_id=NEW.id)
            {extra}
            THEN RAISE EXCEPTION 'Commission requires an Agro plan or audited cost' USING ERRCODE='23514'; END IF;
            RETURN NEW;
        END; $$;
    """


class Migration(migrations.Migration):
    dependencies = [('sales', '0036_agro_recovery')]
    operations = [migrations.RunSQL(guard("""
        AND NOT EXISTS (
            SELECT 1 FROM sales_salecorrection c WHERE c.company_id=2 AND c.sale_id=NEW.id
            AND TG_OP='UPDATE' AND c.before_revision < NEW.revision AND c.after->>'commission_trigger'='MANUAL_COST'
            AND (c.after->>'commission')::numeric=NEW.commission
            AND c.before_revision=(SELECT max(x.before_revision) FROM sales_salecorrection x
                WHERE x.sale_id=NEW.id AND x.before_revision < NEW.revision AND x.after->>'commission_trigger'='MANUAL_COST')
        )
    """), guard())]
