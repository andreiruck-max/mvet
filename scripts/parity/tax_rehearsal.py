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
                        Company.objects.get_or_create(pk=1)
                        prepare()
                        Company.objects.get_or_create(pk=2, defaults={'name': 'Agro', 'active': False})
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
                from unittest.mock import Mock
                probe = Mock(wraps=src, info=src.info, autocommit=True)
                metrics = {}

                def concurrent_commit(query, *args, **kwargs):
                    rows = src.execute(query, *args, **kwargs)
                    if 'FROM sales_taxrule ORDER BY id' in query:
                        src.execute("INSERT INTO sales_taxrule VALUES(92002,'Outra',7,'2026-02-01',NULL,'REVENUE',true)")
                    return rows

                probe.execute.side_effect = concurrent_commit
                with transaction.atomic():
                    self.assertIsNone(verify_tax_rules(probe, slot, previous, metrics=metrics))
                    self.assertEqual(metrics['pending'], 1)
                    probe.reset_mock()
                    self.assertIsNone(verify_tax_rules(probe, slot, previous))
                    self.assertFalse(any('FROM sales_taxrule ORDER BY id' in call.args[0]
                                         for call in probe.execute.call_args_list))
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
                self.assertIsNone(state.pending)
                self.assertIsNone(state.lag_seconds)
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
                self.assertEqual((state.pending, state.lag_seconds), (0, 0))
                from unittest.mock import patch
                src.execute("UPDATE sales_taxrule SET rate=3 WHERE id=92003")
                src.execute("UPDATE sales_taxrule SET rate=6 WHERE id IN (92001,92002)")
                src.execute("DELETE FROM sales_taxrule WHERE id=92003")
                Transition.objects.update(command='refresh')
                src.execute("SELECT pg_sleep(1.05)")  # exercise the real source commit clock
                with patch('scripts.parity.tax_feed.BATCH_SIZE', 1):
                    self.assertTrue(process_tax_request(src, slot))
                state.refresh_from_db()
                self.assertEqual(state.pending, 3)
                self.assertGreaterEqual(state.lag_seconds, 1)
                self.assertLess(state.lag_seconds, 300)
                self.assertEqual(TaxRule.objects.get(pk=92003).rate, 3)
                self.assertEqual(confirmed(), state.checkpoint)
                Transition.objects.update(command='refresh')
                self.assertTrue(process_tax_request(src, slot))
                state.refresh_from_db()
                self.assertEqual((state.pending, state.lag_seconds), (0, 0))
                self.assertIsNone(state.integrity)
                self.assertFalse(TaxRule.objects.filter(pk=92003).exists())
                self.assertEqual(TaxRule.objects.filter(pk__in=[92001,92002], rate=6).count(), 2)

                from .worker import cycle, run
                from django.utils import timezone
                name = src.info.dbname
                with self.assertRaises(ValueError):
                    cycle('postgres', slot)
                src.execute("UPDATE sales_taxrule SET rate=7 WHERE id=92001")
                src.execute("UPDATE sales_taxrule SET rate=8 WHERE id=92002")
                stop = Mock()
                stop.is_set.return_value = False
                stop.wait.side_effect = [False, True]
                with patch('scripts.parity.tax_feed.BATCH_SIZE', 1):
                    self.assertEqual(run(name, slot, stop, full=False), 'stopped')
                self.assertEqual([c.args[0] for c in stop.wait.call_args_list], [0.1, 5])
                state.refresh_from_db()
                self.assertEqual(confirmed(), state.checkpoint)
                self.assertEqual(state.pending, 0)
                self.assertEqual(TaxRule.objects.get(pk=92002).rate, 8)
                previous, updates = state.checkpoint, state.updated
                src.execute("UPDATE sales_taxrule SET rate=9 WHERE id=92002")
                with patch('scripts.parity.worker.psycopg.connect', side_effect=psycopg.OperationalError()):
                    self.assertEqual(cycle(name, slot, full=False), 'failed')
                state.refresh_from_db()
                self.assertEqual(state.checkpoint, previous)
                self.assertEqual(confirmed(), previous)
                self.assertEqual(TransitionIncident.objects.latest('pk').reason, 'connection')
                self.assertEqual(cycle(name, slot, full=False), 'paused')
                Transition.objects.update(command='retry')
                self.assertEqual(cycle(name, slot, full=False), 'idle')
                self.assertEqual(cycle(name, slot, full=False), 'idle')
                state.refresh_from_db()
                self.assertEqual(state.updated, updates + 1)
                self.assertEqual(TaxRule.objects.get(pk=92002).rate, 9)
                # Lose the acknowledgement only, after the destination transaction commits.
                previous, updates = state.checkpoint, state.updated
                src.execute("UPDATE sales_taxrule SET rate=10 WHERE id=92002")
                real = psycopg.connect(dbname=name, autocommit=True)
                proxy = Mock(wraps=real)
                proxy.autocommit = True
                proxy.info = real.info

                def disconnect(query, *args, **kwargs):
                    if 'pg_replication_slot_advance' in query:
                        raise psycopg.OperationalError()
                    return real.execute(query, *args, **kwargs)

                proxy.execute.side_effect = disconnect
                with patch('scripts.parity.worker.psycopg.connect', return_value=proxy):
                    self.assertEqual(cycle(name, slot, full=False), 'reconnect')
                state.refresh_from_db()
                self.assertEqual(confirmed(), previous)
                self.assertNotEqual(state.checkpoint, previous)
                self.assertEqual(state.updated, updates + 1)
                self.assertEqual(cycle(name, slot, full=False), 'idle')
                state.refresh_from_db()
                self.assertEqual(confirmed(), state.checkpoint)
                self.assertEqual(state.updated, updates + 1)
                self.assertEqual(TaxRule.objects.get(pk=92002).rate, 10)
                Transition.objects.update(command='finish')
                self.assertEqual(cycle(name, slot, full=False), 'paused')
                Transition.objects.update(closed_at=timezone.now(), command='')
                self.assertEqual(cycle(name, slot, full=False), 'closed')
            finally:
                src.execute('SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name=%s', (slot,))
                with connection.cursor() as cur:
                    cur.execute("""DROP TRIGGER IF EXISTS lab_tax_lock ON sales_taxrule;
                        DROP FUNCTION IF EXISTS lab_tax_guard(); DROP TABLE IF EXISTS lab_tax_owner""")


class ChannelStream(TestCase):
    def test_linked_payee(self):
        from apps.commissions.models import Payee
        from apps.sales.models import SalesChannel
        from .channel_feed import prepare_channels
        from .tax_feed import process_tax_request

        self.assertEqual(os.environ.get('MVET_SYNTHETIC_CDC'), '1')
        self.assertEqual(os.environ.get('PGHOST'), '127.0.0.1')
        slot = 'lab_' + uuid4().hex
        with psycopg.connect(dbname='postgres', autocommit=True) as admin, database(admin) as src:
            src.execute("""CREATE TABLE sales_taxrule(id bigint PRIMARY KEY,name varchar(120),rate numeric(7,4),
                starts_on date,ends_on date,base varchar(20),active boolean);
                CREATE TABLE commissions_payee(id bigint PRIMARY KEY,name varchar(180),kind varchar(20),
                    default_rate numeric(7,4),active boolean,user_id bigint);
                CREATE TABLE sales_saleschannel(id bigint PRIMARY KEY,name varchar(120),active boolean,
                    commission_payee_id bigint REFERENCES commissions_payee);
                ALTER TABLE sales_taxrule REPLICA IDENTITY FULL;
                ALTER TABLE commissions_payee REPLICA IDENTITY FULL;
                ALTER TABLE sales_saleschannel REPLICA IDENTITY FULL;
                CREATE PUBLICATION lab_pub FOR TABLE sales_taxrule, commissions_payee, sales_saleschannel""")
            try:
                from .channel_feed import TABLES, apply_channel
                src.execute("""INSERT INTO commissions_payee VALUES(96020,'Histórico','REP',2,true,NULL);
                    INSERT INTO sales_saleschannel VALUES(96021,'Histórico CDC',true,96020)""")
                with psycopg.connect(dbname=src.info.dbname, replication='database', autocommit=True) as repl:
                    _, pos, snapshot, _ = repl.execute(
                        f"CREATE_REPLICATION_SLOT {slot} LOGICAL pgoutput (SNAPSHOT 'export')").fetchone()
                    with psycopg.connect(dbname=src.info.dbname) as copy:
                        copy.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                        copy.execute(sql.SQL('SET TRANSACTION SNAPSHOT {}').format(sql.Literal(snapshot)))
                        Company.objects.get_or_create(pk=1)
                        prepare()
                        prepare_channels()
                        src.execute('UPDATE commissions_payee SET default_rate=3 WHERE id=96020')
                        for table, columns in TABLES.items():
                            for row in copy.execute(f"SELECT {','.join(columns)} FROM {table} ORDER BY id"):
                                apply_channel(table, None, row, pos, source_db=src.info.dbname)
                        self.assertEqual(SalesChannel.objects.get(pk=96021).commission_payee.default_rate, 2)
                Company.objects.get_or_create(pk=2, defaults={'name': 'Agro', 'active': False})
                agro = SalesChannel.objects.create(name='Teste CDC', company_id=2)
                local = Payee.objects.create(name='Local', company_id=1, pk=96010)
                state = Transition.objects.create(source_database=src.info.dbname, checkpoint=pos)

                def run():
                    Transition.objects.update(command='retry' if state.failed else 'refresh')
                    result = process_tax_request(src, slot, channels=True)
                    state.refresh_from_db()
                    return result

                src.execute("""INSERT INTO commissions_payee VALUES(96001,'Parceiro','PARTNER_PROFIT',8,true,NULL);
                    INSERT INTO sales_saleschannel VALUES(96002,'Teste CDC',true,96001);
                    INSERT INTO sales_taxrule VALUES(96003,'Regra',7,'2026-01-01',NULL,'PRODUCTS',true)""")
                self.assertTrue(run())
                self.assertTrue(run())
                self.assertEqual(state.inserted, 3)
                self.assertEqual(SalesChannel.objects.get(pk=96021).commission_payee.default_rate, 3)
                self.assertEqual(state.updated, 1)
                channel = SalesChannel.objects.get(pk=96002, company_id=1)
                self.assertEqual(channel.commission_payee.default_rate, 8)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Payee.objects.filter(pk=96001).update(active=False)
                src.execute("""UPDATE commissions_payee SET default_rate=9 WHERE id=96001;
                    UPDATE sales_saleschannel SET active=false WHERE id=96002""")
                self.assertTrue(run())
                channel.refresh_from_db()
                self.assertFalse(channel.active)
                self.assertEqual(channel.commission_payee.default_rate, 9)
                src.execute("DELETE FROM sales_saleschannel WHERE id=96002; DELETE FROM commissions_payee WHERE id=96001")
                self.assertTrue(run())
                self.assertEqual(state.deleted, 2)
                self.assertFalse(Payee.objects.filter(pk=96001).exists())
                self.assertFalse(SalesChannel.objects.filter(pk=96002).exists())
                with transaction.atomic():
                    from apps.core.transition import TransitionFailure
                    with self.assertRaises(TransitionFailure):
                        apply_channel('commissions_payee', None, [96012,'Usuário','REP',5,True,1], state.checkpoint)
                    self.assertFalse(Payee.objects.filter(pk=96012).exists())
                from django.contrib.auth import get_user_model
                from django.core.exceptions import PermissionDenied
                from apps.accounts.models import UserCompanyAccess
                from apps.core.models import AuditLog
                from .channel_feed import approve_identity

                users = get_user_model().objects
                admin_user = users.create_superuser('lab-authorizer', password=None)
                other = users.create_user('lab-agro')
                target = users.create_user('lab-primary')
                rules = {'core.view_own_commissions': True}
                UserCompanyAccess.objects.create(user=other, company_id=2, rules=rules)
                grant = UserCompanyAccess.objects.create(user=target, company_id=1, rules=rules)
                account = users.filter(pk=target.pk).values().get()
                source_id = other.pk
                src.execute('UPDATE commissions_payee SET user_id=%s WHERE id=96020', (source_id,))
                self.assertFalse(run())
                self.assertIsNone(Payee.objects.get(pk=96020).user_id)
                with self.assertRaises(PermissionDenied):
                    approve_identity(target, src.info.dbname, source_id, 96020, target.pk)
                with self.assertRaises(TransitionFailure):
                    approve_identity(admin_user, src.info.dbname, source_id, 96020, other.pk)
                approve_identity(admin_user, src.info.dbname, source_id, 96020, target.pk)
                self.assertTrue(AuditLog.objects.filter(actor=admin_user, operation='cdc_identity').exists())
                self.assertTrue(run())
                self.assertEqual(Payee.objects.get(pk=96020).user_id, target.pk)
                self.assertFalse(Payee.objects.filter(user=other).exists())
                self.assertEqual(account, users.filter(pk=target.pk).values().get())
                grant.refresh_from_db()
                self.assertEqual(grant.rules, rules)
                with self.assertRaises(TransitionFailure):
                    approve_identity(admin_user, src.info.dbname, source_id, 96011, target.pk)
                src.execute('UPDATE commissions_payee SET default_rate=6 WHERE id=96020')
                self.assertTrue(run())
                grant.active = False
                grant.save()
                self.assertFalse(run())
                src.execute('UPDATE commissions_payee SET user_id=NULL WHERE id=96020')
                self.assertTrue(run())
                self.assertIsNone(Payee.objects.get(pk=96020).user_id)
                grant.active = True
                grant.save()
                from .channel_feed import translate
                with self.assertRaises(TransitionFailure):
                    translate('commissions_payee', (96020,'Histórico','REP',6,True,source_id),
                              state.checkpoint, src.info.dbname)
                previous = state.checkpoint
                src.execute("""UPDATE sales_taxrule SET rate=11;
                    INSERT INTO commissions_payee VALUES(96010,'Outro','REP',5,true,NULL)""")
                self.assertFalse(run())
                self.assertEqual(state.checkpoint, previous)
                self.assertEqual(TaxRule.objects.get(pk=96003).rate, 7)
                local.refresh_from_db()
                agro.refresh_from_db()
                self.assertEqual(local.name, 'Local')
                self.assertTrue(agro.active)
                self.assertIsNone(agro.commission_payee_id)
            finally:
                src.execute('SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name=%s', (slot,))


class CatalogScenario:
    def exercise_catalog(self, *, inconsistent, ledger=False, invalid=False, sales=False, revisions=False, finance=False, purchases=False, consumption=False, commissions=False, audit=False, integrated=False, crm=False, inventory_history=False, notifications=False, bank_history=False, documents=False, recovery=False, settings_history=False):
        from apps.products.models import Product, ProductComposition, CompanyProductPolicy
        from .channel_feed import prepare_channels
        from .catalog_feed import prepare_catalog
        from .tax_feed import process_tax_request

        self.assertEqual(os.environ.get('MVET_SYNTHETIC_CDC'), '1')
        self.assertEqual(os.environ.get('PGHOST'), '127.0.0.1')
        slot = 'lab_' + uuid4().hex
        with psycopg.connect(dbname='postgres', autocommit=True) as admin, database(admin) as src:
            src.execute("""CREATE TABLE sales_taxrule(id bigint PRIMARY KEY,name varchar(120),rate numeric(7,4),
                starts_on date,ends_on date,base varchar(20),active boolean);
                CREATE TABLE products_brand(id bigint PRIMARY KEY,name varchar(120),active boolean);
                CREATE TABLE products_productcategory(id bigint PRIMARY KEY,name varchar(120),active boolean);
                CREATE TABLE products_product(id bigint PRIMARY KEY,sku varchar(60) UNIQUE,name varchar(240),
                    unit varchar(12),kind varchar(10),minimum numeric(18,4),active boolean,quantity numeric(18,4),
                    value numeric(24,6),average_cost numeric(24,6),brand_id bigint REFERENCES products_brand,
                    category_id bigint REFERENCES products_productcategory,markup numeric(8,2),fixed_sale_price numeric(14,2));
                CREATE TABLE products_productcomposition(id bigint PRIMARY KEY,quantity numeric(18,4),
                    component_id bigint REFERENCES products_product,kit_id bigint REFERENCES products_product);
                ALTER TABLE sales_taxrule REPLICA IDENTITY FULL;
                CREATE TABLE inventory_stocklocation(id bigint PRIMARY KEY,name varchar(120),active boolean);
                CREATE TABLE inventory_stockbalance(id bigint PRIMARY KEY,quantity numeric(18,4),
                    product_id bigint REFERENCES products_product,location_id bigint REFERENCES inventory_stocklocation,
                    average_cost numeric(24,6),value numeric(24,6));
                ALTER TABLE inventory_stocklocation REPLICA IDENTITY FULL;
                ALTER TABLE inventory_stockbalance REPLICA IDENTITY FULL;
                ALTER TABLE products_brand REPLICA IDENTITY FULL;
                ALTER TABLE products_productcategory REPLICA IDENTITY FULL;
                ALTER TABLE products_product REPLICA IDENTITY FULL;
                ALTER TABLE products_productcomposition REPLICA IDENTITY FULL;
                CREATE PUBLICATION lab_pub FOR TABLE sales_taxrule,products_brand,products_productcategory,
                    products_product,products_productcomposition,inventory_stocklocation,inventory_stockbalance""")
            source_name = src.info.dbname
            try:
                from .catalog_feed import CATALOG, apply_catalog, reconcile_balances
                src.execute("""INSERT INTO inventory_stocklocation VALUES(97001,'CDC Matriz',true),(97002,'CDC Full',true);
                    INSERT INTO products_product VALUES
                    (98000,'BASE','Inicial','UN','SIMPLE',1,true,1,5,5,NULL,NULL,NULL,NULL);
                    INSERT INTO inventory_stockbalance VALUES(97000,1,98000,97001,5,5)""")
                if ledger:
                    from . import ledger_scenario
                    ledger_scenario.seed(src)
                    if sales:
                        from . import sales_scenario
                        sales_scenario.seed(src)
                        if recovery == 'snapshot':
                            from . import recovery_scenario
                            sales_scenario.cancel(src)
                            recovery_scenario.restore(src)
                        if settings_history:
                            from . import settings_scenario
                            settings_scenario.seed(src)
                        if documents:
                            from . import document_scenario
                            document_scenario.seed(src)
                        if bank_history:
                            from . import bank_history_scenario
                            bank_history_scenario.seed(src)
                        if notifications:
                            from . import notification_scenario
                            notification_scenario.seed(src)
                        if inventory_history:
                            from . import inventory_history_scenario
                            inventory_history_scenario.seed(src)
                        if crm:
                            from . import crm_scenario
                            crm_scenario.seed(src)
                        if audit:
                            from . import audit_scenario
                            audit_scenario.seed(src)
                        if commissions:
                            from . import commission_scenario
                            commission_scenario.seed(src)
                        if purchases:
                            from . import purchase_scenario
                            purchase_scenario.seed(src)
                            if consumption:
                                purchase_scenario.seed_consumption(src)
                        if finance:
                            sales_scenario.seed_receivable(src)
                with psycopg.connect(dbname=src.info.dbname, replication='database', autocommit=True) as repl:
                    _, pos, snapshot, _ = repl.execute(
                        f"CREATE_REPLICATION_SLOT {slot} LOGICAL pgoutput (SNAPSHOT 'export')").fetchone()
                    with transaction.atomic(), psycopg.connect(dbname=src.info.dbname) as copy:
                        copy.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                        copy.execute(sql.SQL('SET TRANSACTION SNAPSHOT {}').format(sql.Literal(snapshot)))
                        Company.objects.get_or_create(pk=1)
                        prepare()
                        prepare_channels()
                        prepare_catalog()
                        src.execute("UPDATE products_product SET name='Revisado' WHERE id=98000")
                        for table, columns in CATALOG.items():
                            for row in copy.execute(f"SELECT {','.join(columns)} FROM {table} ORDER BY id"):
                                apply_catalog(table, None, row, pos)
                        from django.db import connection
                        with connection.cursor() as cur:
                            reconcile_balances(cur, pos)
                        if ledger:
                            ledger_scenario.snapshot(copy, pos)
                            if sales:
                                if audit:
                                    audit_scenario.local_history()
                                sales_scenario.snapshot(copy, pos)
                        self.assertEqual(Product.objects.get(pk=98000).name, 'Inicial')
                        Company.objects.get_or_create(pk=2, defaults={'name': 'Agro', 'active': False})
                        state = Transition.objects.create(source_database=src.info.dbname, checkpoint=pos)

                if integrated:
                    from .integrated_scenario import exercise
                    return exercise(self, src, state, slot, admin)

                def run():
                    Transition.objects.update(command='refresh')
                    result = process_tax_request(src, slot, catalog=True, ledger=ledger, channels=sales, sales=sales)
                    state.refresh_from_db()
                    return result

                if sales:
                    if recovery:
                        from . import recovery_scenario
                        return recovery_scenario.exercise(self, src, state, run, recovery)
                    if settings_history:
                        return settings_scenario.exercise(self, src, state, run)
                    if documents:
                        return document_scenario.exercise(self, src, state, run)
                    if bank_history:
                        return bank_history_scenario.exercise(self, src, state, run)
                    if notifications:
                        return notification_scenario.exercise(self, src, state, run)
                    if inventory_history:
                        return inventory_history_scenario.exercise(self, src, state, run)
                    if crm:
                        return crm_scenario.exercise(self, src, state, run)
                    if audit:
                        return audit_scenario.exercise(self, src, state, run)
                    if commissions:
                        return commission_scenario.exercise(self, src, state, run)
                    if purchases:
                        if consumption:
                            return purchase_scenario.consumption(self, src, state, run)
                        return purchase_scenario.exercise(self, src, state, run)
                    if finance:
                        return sales_scenario.receivable(self, src, state, run)
                    if revisions:
                        return sales_scenario.revisions(self, src, state, run)
                    if invalid:
                        return sales_scenario.inconsistent_cost(self, src, state, run)
                    return sales_scenario.exercise(self, src, state, run)
                if ledger:
                    return ledger_scenario.exercise(self, src, state, run, invalid=invalid)
                src.execute("""INSERT INTO products_brand VALUES(98001,'Marca CDC',true);
                    INSERT INTO products_productcategory VALUES(98002,'Categoria CDC',true);
                    INSERT INTO products_product VALUES
                    (98003,'00090','Item','UN','SIMPLE',2,true,3,30.000003,10.000001,98001,98002,20,NULL),
                    (98004,'KIT90','Kit','UN','KIT',0,true,0,0,0,NULL,NULL,NULL,45);
                    INSERT INTO products_productcomposition VALUES(98005,2,98003,98004);
                    INSERT INTO inventory_stockbalance VALUES(97003,2,98003,97001,10.000001,20.000002),
                    (97004,1,98003,97002,10.000001,10.000001)""")
                with transaction.atomic():
                    local = Product.objects.create(pk=98999, sku='00090', name='Exclusivo do destino')
                    self.assertFalse(run())
                    local.refresh_from_db()
                    self.assertEqual(local.name, 'Exclusivo do destino')
                    self.assertEqual(state.checkpoint, pos)
                    self.assertFalse(Product.objects.filter(pk=98003).exists())
                    transaction.set_rollback(True)
                state.refresh_from_db()
                self.assertTrue(run())
                self.assertTrue(run())
                self.assertEqual(state.inserted, 7)
                self.assertEqual(state.updated, 1)
                self.assertEqual(Product.objects.get(pk=98000).name, 'Revisado')
                product = Product.objects.get(sku='00090')
                self.assertEqual(str(product.average_cost), '10.000001')
                self.assertEqual(product.brand.name, 'Marca CDC')
                self.assertEqual(product.category.name, 'Categoria CDC')
                self.assertEqual(ProductComposition.objects.get(kit_id=98004).component, product)
                primary = CompanyProductPolicy.objects.get(product=product, company_id=1)
                agro = CompanyProductPolicy.objects.create(product=product, company_id=2, minimum=8, fixed_sale_price=40)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Product.objects.filter(pk=product.pk).update(active=False)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    CompanyProductPolicy.objects.filter(pk=primary.pk).update(minimum=99)
                src.execute("""UPDATE products_product SET minimum=5,markup=NULL,fixed_sale_price=32 WHERE id=98003;
                    DELETE FROM products_productcomposition; DELETE FROM products_product WHERE id=98004""")
                self.assertTrue(run())
                primary.refresh_from_db()
                agro.refresh_from_db()
                self.assertEqual((primary.minimum, primary.markup, primary.fixed_sale_price), (5, None, 32))
                self.assertEqual((agro.minimum, agro.fixed_sale_price), (8, 40))
                self.assertFalse(Product.objects.filter(pk=98004).exists())
                self.assertEqual(state.deleted, 2)
                from apps.inventory.models import StockBalance, StockMovement
                from decimal import Decimal
                local_balance = StockBalance.objects.create(company_id=2, product=product, location_id=97001,
                    quantity=2, value=40, average_cost=20)
                src.execute("""UPDATE inventory_stockbalance SET quantity=3,value=36,average_cost=12 WHERE id=97003;
                    UPDATE inventory_stockbalance SET quantity=1,value=12,average_cost=12 WHERE id=97004;
                    UPDATE products_product SET quantity=4,value=48,average_cost=12 WHERE id=98003""")
                self.assertTrue(run())
                self.assertTrue(run())
                product.refresh_from_db()
                self.assertEqual((product.quantity,product.value,product.average_cost),(6,88,Decimal('14.666667')))
                self.assertEqual(StockBalance.objects.get(pk=97003,company_id=1).average_cost,12)
                local_balance.refresh_from_db()
                self.assertEqual((local_balance.quantity,local_balance.value,local_balance.average_cost),(2,40,20))
                with self.assertRaises(IntegrityError), transaction.atomic():
                    StockBalance.objects.filter(pk=97003).update(quantity=55)
                src.execute("""DELETE FROM inventory_stockbalance WHERE id=97004;
                    UPDATE products_product SET quantity=3,value=36 WHERE id=98003""")
                self.assertTrue(run())
                product.refresh_from_db()
                self.assertEqual((product.quantity,product.value,product.average_cost),(5,76,Decimal('15.200000')))
                self.assertFalse(StockMovement.objects.filter(product=product).exists())
                if inconsistent:
                    previous = state.checkpoint
                    src.execute("UPDATE inventory_stockbalance SET quantity=4,value=48 WHERE id=97003")
                    self.assertFalse(run())
                    self.assertEqual(previous, state.checkpoint)
                    self.assertEqual(StockBalance.objects.get(pk=97003).quantity,3)
                    self.assertEqual(TransitionIncident.objects.order_by('-id').first().reason, 'integrity')
                    return
                previous = state.checkpoint
                src.execute("UPDATE products_brand SET name='Mudança'; DELETE FROM inventory_stockbalance WHERE product_id=98003; DELETE FROM products_product WHERE id=98003")
                self.assertFalse(run())
                self.assertEqual(state.checkpoint, previous)
                self.assertEqual(TransitionIncident.objects.order_by('-id').first().reason, 'conflict')
                self.assertEqual(StockBalance.objects.get(pk=97003).quantity,3)
                product.refresh_from_db()
                agro.refresh_from_db()
                self.assertEqual(product.brand.name, 'Marca CDC')
                self.assertEqual(agro.fixed_sale_price, 40)
            finally:
                with psycopg.connect(dbname=source_name, autocommit=True) as cleanup:
                    cleanup.execute('SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name=%s AND database=current_database()', (slot,))



# A separate outer transaction per slot avoids waiting for a previous test's writes.
class CatalogStream(CatalogScenario, TestCase):
    def test_shared_catalog(self):
        self.exercise_catalog(inconsistent=False)


class UnbalancedStock(CatalogScenario, TestCase):
    def test_unbalanced_stock_blocks_checkpoint(self):
        self.exercise_catalog(inconsistent=True)


class LedgerStream(CatalogScenario, TestCase):
    def test_opening_sale_reversal(self):
        self.exercise_catalog(inconsistent=False, ledger=True)


class InvalidReversal(CatalogScenario, TestCase):
    def test_reversal_must_offset_original_even_if_balanced(self):
        self.exercise_catalog(inconsistent=False, ledger=True, invalid=True)


class SalesStream(CatalogScenario, TestCase):
    def test_sale_snapshot_cancel_and_confirm(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True)


class InconsistentSaleCost(CatalogScenario, TestCase):
    def test_cent_difference_blocks_whole_sale(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, invalid=True)


class SalesRevisions(CatalogScenario, TestCase):
    def test_audited_sale_changes(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, revisions=True)


class SaleReceivable(CatalogScenario, TestCase):
    def test_partial_receipt_reversal_and_invalid_entry(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, finance=True)


class PurchaseStream(CatalogScenario, TestCase):
    def test_purchase_payable(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, purchases=True)


class ConsumptionStream(CatalogScenario, TestCase):
    def test_consumption_competence_and_taxes(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, purchases=True, consumption=True)


class CommissionStream(CatalogScenario, TestCase):
    def test_netting_and_reversals(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, commissions=True)



class AuditStream(CatalogScenario, TestCase):
    def test_audit_identity_and_conflicts(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, audit=True)


class IntegratedStream(CatalogScenario, TransactionTestCase):
    def test_full_worker_resume(self):
        from django.db import connection
        try:
            self.exercise_catalog(inconsistent=False, ledger=True, sales=True, commissions=True,
                                  purchases=True, consumption=True, audit=True, integrated=True, crm=True)
        finally:
            with transaction.atomic(), connection.cursor() as cur:
                from .tax_feed import guard
                guard()
                from .notification_feed import TARGETS
                from .bank_history_feed import BANK_TARGETS
                from .document_feed import DOCUMENT_TARGETS
                from .settings_feed import SETTINGS_TARGETS
                archives = [sql.Identifier(name) for name in (*SETTINGS_TARGETS.values(), *DOCUMENT_TARGETS.values(), *TARGETS.values(), *BANK_TARGETS.values())]
                cur.execute(sql.SQL('DROP TABLE IF EXISTS {}').format(sql.SQL(',').join(archives)))
                cur.execute("""DROP FUNCTION IF EXISTS lab_channel_guard(), lab_tax_guard() CASCADE;
                    DROP TABLE IF EXISTS lab_crm_batch, lab_crm_rules, lab_crm_intake, lab_audit_origin, lab_actor, lab_duepayment, lab_running,
                        lab_primary, lab_identity, lab_imported, lab_tax_owner""")


class CRMStream(CatalogScenario, TestCase):
    def test_contact_history(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, crm=True)


class InventoryHistoryStream(CatalogScenario, TestCase):
    def test_evidence_does_not_replay_stock(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, inventory_history=True)


class NotificationStream(CatalogScenario, TestCase):
    def test_isolated_history(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, notifications=True)


class BankHistoryStream(CatalogScenario, TestCase):
    def test_published_comparisons(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, bank_history=True)


class DocumentStream(CatalogScenario, TestCase):
    def test_fiscal_history(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, documents=True)


class RecoveryStream(CatalogScenario, TestCase):
    def test_recovery(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, recovery='live')


class RecoverySnapshot(CatalogScenario, TestCase):
    def test_recovered_before_snapshot(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, recovery='snapshot')


class RecoveryConflict(CatalogScenario, TestCase):
    def test_reject_mismatched_fees(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, recovery='invalid')


class SettingsStream(CatalogScenario, TestCase):
    def test_separate_settings(self):
        self.exercise_catalog(inconsistent=False, ledger=True, sales=True, settings_history=True)
