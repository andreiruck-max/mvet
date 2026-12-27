import os
from uuid import uuid4

import psycopg
from psycopg import sql
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase

from apps.core.models import Company, Transition, TransitionIncident
from apps.core.transition import process_request
from apps.sales.models import TaxRule
from .cdc_lab import database
from .tax_feed import apply, consume, prepare


class TaxStream(TestCase):
    def test_feed(self):
        self.assertEqual(os.environ.get("MVET_SYNTHETIC_CDC"), "1")
        self.assertEqual(os.environ.get("PGHOST"), "127.0.0.1")
        slot = 'lab_' + uuid4().hex
        with psycopg.connect(dbname='postgres', autocommit=True) as admin, database(admin) as src:
            src.execute("""CREATE TABLE sales_taxrule(id bigint PRIMARY KEY,name varchar(120),rate numeric(7,4),
                starts_on date,ends_on date,base varchar(20),active boolean);
                ALTER TABLE sales_taxrule REPLICA IDENTITY FULL;
                INSERT INTO sales_taxrule VALUES (91001,'Histórica',8,'2026-01-01',NULL,'PRODUCTS',true);
                CREATE PUBLICATION lab_pub FOR TABLE sales_taxrule""")
            try:
                with psycopg.connect(dbname=src.info.dbname, replication='database', autocommit=True) as repl:
                    _, pos, snapshot, _ = repl.execute(
                        f"CREATE_REPLICATION_SLOT {slot} LOGICAL pgoutput (SNAPSHOT 'export')").fetchone()
                    with psycopg.connect(dbname=src.info.dbname) as copy:
                        copy.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                        copy.execute(sql.SQL('SET TRANSACTION SNAPSHOT {}').format(sql.Literal(snapshot)))
                        src.execute("""UPDATE sales_taxrule SET rate=9.1250;
                            INSERT INTO sales_taxrule VALUES(91002,'Nova',3,'2026-02-01',NULL,'REVENUE',true)""")
                        prepare()
                        Company.objects.get_or_create(pk=2, defaults={'name': 'Agro'})
                        defaults = dict(name='Local', rate=1, starts_on='2026-01-01', base='PRODUCTS')
                        TaxRule.objects.create(pk=91003, company_id=2, **defaults)
                        TaxRule.objects.create(pk=91004, company_id=1, **defaults)
                        for row in copy.execute('SELECT * FROM sales_taxrule'):
                            apply(None, row, pos)
                        state = Transition.objects.create(source_database=src.info.dbname, checkpoint=pos)
                historical = TaxRule.objects.filter(pk=91001, company_id=1)
                self.assertEqual(historical.get().rate, 8)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    historical.update(rate=99)

                def run():
                    Transition.objects.update(command='retry' if state.failed else 'refresh')
                    ok = process_request(lambda checkpoint: consume(src, slot, checkpoint))
                    state.refresh_from_db()
                    return ok

                self.assertTrue(run())
                self.assertTrue(run())
                self.assertEqual(historical.get().rate, 9.125)
                self.assertEqual((state.inserted, state.updated), (1, 1))
                self.assertGreater(TaxRule.objects.create(company_id=1, **defaults).pk, 91004)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    historical.delete()
                src.execute("DELETE FROM sales_taxrule WHERE id=91002")
                self.assertTrue(run())
                self.assertFalse(TaxRule.objects.filter(pk=91002).exists())
                self.assertEqual(state.deleted, 1)
                previous = state.checkpoint
                src.execute("""UPDATE sales_taxrule SET rate=10;
                    INSERT INTO sales_taxrule VALUES(91003,'Colisão',10,'2026-01-01',NULL,'PRODUCTS',true)""")
                self.assertFalse(run())
                self.assertEqual(state.checkpoint, previous)
                self.assertEqual(historical.get().rate, 9.125)
                self.assertEqual(TransitionIncident.objects.get().reason, 'conflict')
                self.assertEqual(TaxRule.objects.get(pk=91003, company_id=2).rate, 1)
                self.assertEqual(TaxRule.objects.get(pk=91004, company_id=1).rate, 1)
                self.assertEqual(src.execute('SELECT rate FROM sales_taxrule WHERE id=91001').fetchone()[0], 10)
            finally:
                src.execute('SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name=%s', (slot,))


class DurableTaxFeed(TransactionTestCase):
    def test_acknowledgement_requires_commit(self):
        from django.db import connection
        from .tax_feed import process_tax_request

        self.assertEqual(os.environ.get('MVET_SYNTHETIC_CDC'), '1')
        self.assertEqual(os.environ.get('PGHOST'), '127.0.0.1')
        slot = 'lab_' + uuid4().hex
        with psycopg.connect(dbname='postgres', autocommit=True) as admin, database(admin) as src:
            src.execute("""CREATE TABLE sales_taxrule(id bigint PRIMARY KEY,name varchar(120),rate numeric(7,4),
                starts_on date,ends_on date,base varchar(20),active boolean);
                ALTER TABLE sales_taxrule REPLICA IDENTITY FULL;
                CREATE PUBLICATION lab_pub FOR TABLE sales_taxrule""")
            try:
                pos = src.execute("SELECT lsn::text FROM pg_create_logical_replication_slot(%s,'pgoutput')",
                                  (slot,)).fetchone()[0]
                Company.objects.get_or_create(pk=1)
                with transaction.atomic():
                    prepare()
                state = Transition.objects.create(source_database=src.info.dbname, checkpoint=pos, command='refresh')
                src.execute("INSERT INTO sales_taxrule VALUES(92001,'Nova',3,'2026-02-01',NULL,'REVENUE',true)")

                def confirmed():
                    return src.execute("""SELECT confirmed_flush_lsn::text FROM pg_replication_slots
                        WHERE slot_name=%s""", (slot,)).fetchone()[0]

                with transaction.atomic():
                    self.assertTrue(process_tax_request(src, slot))
                    self.assertEqual(confirmed(), pos)
                    transaction.set_rollback(True)
                self.assertEqual(confirmed(), pos)
                self.assertFalse(TaxRule.objects.filter(pk=92001).exists())
                self.assertTrue(process_tax_request(src, slot))
                state.refresh_from_db()
                self.assertNotEqual(state.checkpoint, pos)
                self.assertEqual(confirmed(), state.checkpoint)
                self.assertEqual(state.inserted, 1)
                self.assertTrue(TaxRule.objects.filter(pk=92001, company_id=1).exists())
                # Simulate loss of acknowledgement after a committed update.
                src.execute("UPDATE sales_taxrule SET rate=4 WHERE id=92001")
                Transition.objects.update(command='refresh')
                self.assertTrue(process_request(lambda checkpoint: consume(src, slot, checkpoint)))
                self.assertEqual(confirmed(), state.checkpoint)
                Transition.objects.update(command='refresh')
                self.assertTrue(process_tax_request(src, slot))
                state.refresh_from_db()
                self.assertEqual(confirmed(), state.checkpoint)
                self.assertEqual(state.updated, 1)
                self.assertEqual(TaxRule.objects.get(pk=92001).rate, 4)
                from .tax_feed import verify_tax_rules
                previous = state.checkpoint
                src.execute("INSERT INTO sales_taxrule VALUES(92002,'Outra',7,'2026-02-01',NULL,'REVENUE',true)")
                with transaction.atomic():
                    self.assertIsNone(verify_tax_rules(src, slot, previous))
                Transition.objects.update(command='refresh')
                self.assertTrue(process_tax_request(src, slot))
                state.refresh_from_db()
                previous = state.checkpoint
                TaxRule.objects.create(pk=93000, name='Local', rate=2, starts_on='2026-02-01', base='REVENUE', company_id=1)
                with transaction.atomic():
                    self.assertEqual(verify_tax_rules(src, slot, previous), 2)
                    # Simulate storage drift with unchanged row count and aggregate rate.
                    with connection.cursor() as cur:
                        cur.execute("SET LOCAL mvet.lab_apply='on'")
                        cur.execute("UPDATE sales_taxrule SET rate=11-rate WHERE id IN (92001,92002)")
                src.execute("INSERT INTO sales_taxrule VALUES(92003,'Pendente',2,'2026-02-01',NULL,'PRODUCTS',true)")
                Transition.objects.update(command='refresh')
                self.assertFalse(process_tax_request(src, slot))
                state.refresh_from_db()
                self.assertTrue(state.failed)
                self.assertEqual(TransitionIncident.objects.get().reason, 'integrity')
                self.assertFalse(TaxRule.objects.filter(pk=92003).exists())
                self.assertEqual(confirmed(), previous)
                self.assertEqual(state.checkpoint, previous)
                with transaction.atomic(), connection.cursor() as cur:
                    cur.execute("SET LOCAL mvet.lab_apply='on'")
                    cur.execute("UPDATE sales_taxrule SET rate=11-rate WHERE id IN (92001,92002)")
                Transition.objects.update(command='retry')
                self.assertTrue(process_tax_request(src, slot))
                state.refresh_from_db()
                self.assertEqual(state.inserted, 3)
                self.assertEqual(confirmed(), state.checkpoint)
                self.assertIsNone(state.integrity)
            finally:
                src.execute('SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name=%s', (slot,))
                with connection.cursor() as cur:
                    cur.execute("""DROP TRIGGER IF EXISTS lab_tax_lock ON sales_taxrule;
                        DROP FUNCTION IF EXISTS lab_tax_guard(); DROP TABLE IF EXISTS lab_tax_owner""")
