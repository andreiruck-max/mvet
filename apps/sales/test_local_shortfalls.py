from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from threading import Barrier
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import close_old_connections, connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserCompanyAccess
from apps.inventory.models import StockLocation, StockMovement
from apps.inventory.services import execute
from apps.products.models import Product
from apps.products.services import set_components
from .corrections import FIELDS, correct_sale
from .recovery import recover_sale
from .selectors import sale_shortfalls
from .services import cancel, confirm
from .tests import Fixture


class LocalShortfallsTests(Fixture, TestCase):
    def test_only_the_increment_belongs_to_each_issue(self):
        other = StockLocation.objects.create(name='Segundo depósito')
        execute(actor=self.actor, key=uuid4(), kind='RECEIPT', date=timezone.localdate(),
                reason='Outro local', product_id=self.product.pk, location_id=other.pk, quantity=D(25), cost=D(8))
        first = self.confirmed(items=[(self.product.pk, D('12.5'))])
        second = self.confirmed(invoice_number='101', items=[(self.product.pk, D(3))])
        confirm(actor=self.actor, sale_id=second.pk, revision=1)
        first_row, = sale_shortfalls(first, actor=self.actor)
        second_row, = sale_shortfalls(second, actor=self.actor)
        self.assertEqual((first_row['location'], first_row['issued'], first_row['shortfall']),
                         (self.location.name, D('12.5'), D('2.5')))
        self.assertEqual(second_row['shortfall'], D(3))
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, D('19.5'))
        call_command('check_inventory')

    def test_kit_records_its_physical_component_and_keeps_each_issue(self):
        kit = Product.objects.create(sku='KIT-LOCAL', name='Kit sintético', kind='KIT')
        set_components(actor=self.actor, kit_id=kit.pk, items=[(self.product.pk, D(3))])
        sale = self.confirmed(items=[(kit.pk, D(4)), (self.product.pk, D(1))])
        rows = sale_shortfalls(sale, actor=self.actor)
        self.assertEqual([(row['sku'], row['shortfall']) for row in rows],
                         [(self.product.sku, D(2)), (self.product.sku, D(1))])
        self.assertEqual([row['movement_id'] for row in rows],
                         list(sale.stock_operation.movements.order_by('pk').values_list('pk', flat=True)))

    def test_cancellation_recovery_and_location_change_follow_the_correct_issue(self):
        sale = self.confirmed(items=[(self.product.pk, D(12))])
        original = sale.stock_operation.movements.get()
        self.client.force_login(self.actor)
        url = reverse('sale_detail', args=[sale.pk])
        sale = cancel(actor=self.actor, sale_id=sale.pk, reason='Correção sintética')
        self.assertContains(self.client.get(url), 'Saída estornada pelo cancelamento da venda.')
        self.receive(self.product, D(1), D(5))
        sale = recover_sale(actor=self.actor, sale_id=sale.pk, revision=sale.revision,
                            key=uuid4(), fees=sale.fees, reason='Recuperação sintética')
        row, = sale_shortfalls(sale, actor=self.actor)
        self.assertEqual((row['shortfall'], original.local_before_quantity), (D(1), D(10)))
        self.assertNotEqual(row['movement_id'], original.pk)
        other = StockLocation.objects.create(name='Estoque suficiente')
        execute(actor=self.actor, key=uuid4(), kind='RECEIPT', date=timezone.localdate(),
                reason='Outro local', product_id=self.product.pk, location_id=other.pk, quantity=D(20), cost=D(5))
        sale = correct_sale(actor=self.actor, sale_id=sale.pk, revision=sale.revision, key=uuid4(),
                            reason='Depósito correto', location_id=other.pk, values={f: getattr(sale, f) for f in FIELDS})
        self.assertEqual(sale_shortfalls(sale, actor=self.actor), [])
        self.assertNotContains(self.client.get(url), 'Saída sem saldo próprio')
        original.refresh_from_db()
        self.assertEqual(original.local_before_quantity, D(10))

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_direct_detail_requires_buyer_scope_and_stock_permission(self):
        sale = self.confirmed(items=[(self.product.pk, D(12))])
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=1, can_view_group=True,
                                                 rules={'core.view_sales': True})
        self.client.force_login(self.operator)
        url = reverse('sale_detail', args=[sale.pk])
        self.assertNotContains(self.client.get(url), 'Saída sem saldo próprio')
        grant.rules['core.view_stock'] = True
        grant.save(update_fields=['rules'])
        detail = self.client.get(url)
        self.assertContains(detail, 'Saída sem saldo próprio')
        self.assertNotContains(detail, 'Custo unitário original')
        session = self.client.session
        for selection in ('group', '2'):
            session['company_selection'] = selection
            session.save()
            self.assertEqual(self.client.get(url).status_code, 403)


class LocalShortfallsTransactionTests(Fixture, TransactionTestCase):
    def test_simultaneous_sales_only_use_the_same_units_once(self):
        drafts = [self.draft(items=[(self.product.pk, D(8))], invoice_number=number) for number in ('100', '101')]
        barrier = Barrier(2)
        actor_id = self.actor.pk

        def sell(draft):
            close_old_connections()
            try:
                actor = User.objects.get(pk=actor_id)
                barrier.wait(timeout=10)
                sale = confirm(actor=actor, sale_id=draft.pk, revision=draft.revision)
                return sum((row['shortfall'] for row in sale_shortfalls(sale, actor=actor)), D(0))
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            shortages = sorted(pool.map(sell, drafts))
        self.assertEqual(shortages, [D(0), D(6)])
        call_command('check_inventory')

    def test_legacy_issue_is_read_without_writing_to_the_ledger(self):
        sale = self.confirmed(items=[(self.product.pk, D(12))])
        self.receive(self.product, D(70), D(7))
        issue = sale.stock_operation.movements.get()
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate([('inventory', '0015_owner_ledger_integrity')])
        finally:
            MigrationExecutor(connection).migrate(latest)
        with self.assertNumQueries(1):
            row, = sale_shortfalls(sale, actor=self.actor)
        self.assertEqual((row['movement_id'], row['shortfall']), (issue.pk, D(2)))
        self.assertFalse(StockMovement.objects.exclude(local_before_quantity=None).exists())
