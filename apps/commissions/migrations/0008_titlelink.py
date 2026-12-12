from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('commissions', '0006_titlelink'),
        ('commissions', '0007_payee_company_identity'),
        ('finance', '0014_merge_managerial_classifications'),
    ]

    operations = [
        migrations.RunSQL(
            "CREATE FUNCTION mvet_check_commission_owner() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN IF NOT EXISTS (SELECT 1 FROM finance_financialtitle t JOIN commissions_payee p "
            "ON p.company_id=t.company_id WHERE t.id=NEW.title_id AND p.id=NEW.payee_id) THEN "
            "RAISE EXCEPTION 'Commission company mismatch'; END IF; RETURN NEW; END; $$; "
            "CREATE TRIGGER commission_link_owner BEFORE INSERT ON commissions_titlelink "
            "FOR EACH ROW EXECUTE FUNCTION mvet_check_commission_owner()",
            "DROP TRIGGER commission_link_owner ON commissions_titlelink; DROP FUNCTION mvet_check_commission_owner()",
        ),
    ]
