from decimal import Decimal as D
from uuid import uuid4

from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.inventory.models import StockLocation, StockOperation
from apps.inventory.services import _apply, domain_lock, execute
from apps.products.models import Product
from apps.products.services import set_components
from .corrections import FIELDS, correct_sale
from .models import SaleMovementOrigin
from .recovery import recover_sale
from .selectors import sale_shortfalls
from .services import cancel
from .tests import Fixture


class KitSale(Fixture):
    def mixed_sale(self, simple_quantity=D(2)):
        self.confirmed(items=[(self.product.pk, D(10))])
        kit = Product.objects.create(sku='KIT-ORIGEM', name='Kit sintético', kind='KIT')
        set_components(actor=self.actor, kit_id=kit.pk, items=[(self.product.pk, D(1))])
        return self.confirmed(invoice_number='101', items=[(self.product.pk, simple_quantity), (kit.pk, D(2))])

    def recover(self, sale):
        sale = cancel(actor=self.actor, sale_id=sale.pk, reason='Cancelar no teste')
        args = dict(actor=self.actor, sale_id=sale.pk, revision=sale.revision, key=uuid4(),
                    fees=sale.fees, reason='Recuperar no teste')
        recover_sale(**args)
        return recover_sale(**args)


class MovementOriginTests(KitSale, TestCase):
    def test_same_sku_and_quantity_keep_their_different_sale_lines(self):
        sale = self.mixed_sale()
        items = list(sale.items.all())
        expected = [(item.pk, item.sku_snapshot, self.product.sku) for item in items]

        def assert_sources(current):
            rows = sale_shortfalls(current, actor=self.actor)
            self.assertEqual([(r['item_id'], r['item_sku'], r['sku']) for r in rows], expected)

        assert_sources(sale)
        sale = self.recover(sale)
        assert_sources(sale)
        self.assertEqual(SaleMovementOrigin.objects.count(), 4)
        other = StockLocation.objects.create(name='Outro depósito sintético')
        execute(actor=self.actor, key=uuid4(), kind='REVALUE', date=timezone.localdate(),
                reason='Referência local', product_id=self.product.pk, location_id=other.pk, quantity=D(0), cost=D(5))
        sale = correct_sale(actor=self.actor, sale_id=sale.pk, revision=sale.revision, key=uuid4(),
                            reason='Troca de depósito', location_id=other.pk, values={f: getattr(sale, f) for f in FIELDS})
        assert_sources(sale)
        self.assertEqual(SaleMovementOrigin.objects.count(), 8)
        self.assertEqual([item.consumptions.count() for item in items], [1, 1])
        self.assertEqual(sale.cmv, D(20))

    def test_database_rejects_another_sale_with_the_same_sku_quantity_and_cost(self):
        first = self.confirmed()
        second = self.confirmed(invoice_number='101')
        with transaction.atomic():
            domain_lock()
            product = Product.objects.select_for_update().get(pk=self.product.pk)
            op = StockOperation.objects.create(company_id=first.company_id, actor=self.actor, date=timezone.localdate(),
                                              kind='SALE_RETURN', reason='Teste de vínculo', reversal_of=first.stock_operation)
            movement = _apply(op, product, self.location, D(2), D(10), unit_cost=D(5))
            with self.assertRaises(IntegrityError), transaction.atomic():
                SaleMovementOrigin.objects.create(operation=op, movement=movement,
                                                  consumption=second.items.get().consumptions.get())
            origin = SaleMovementOrigin.objects.create(operation=op, movement=movement,
                                                      consumption=first.items.get().consumptions.get())
            for action in (lambda: SaleMovementOrigin.objects.filter(pk=origin.pk).update(consumption_id=origin.consumption_id),
                           lambda: SaleMovementOrigin.objects.filter(pk=origin.pk).delete()):
                with self.assertRaises(DatabaseError), transaction.atomic():
                    action()


class LegacyMovementOriginTests(KitSale, TransactionTestCase):
    def test_legacy_identical_legs_require_evidence_and_unique_shapes_can_be_recovered(self):
        sale = self.mixed_sale()
        sale = self.recover(sale)
        unique = self.confirmed(invoice_number='102', items=[(self.product.pk, D(3))])
        unique = self.recover(unique)
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate([('sales', '0023_sale_owner_integrity')])
        finally:
            MigrationExecutor(connection).migrate(latest)
        rows = sale_shortfalls(sale, actor=self.actor)
        self.assertEqual([r['item_id'] for r in rows], [None, None])
        self.assertEqual([r['shortfall'] for r in rows], [D(2), D(2)])
        self.client.force_login(self.actor)
        self.assertContains(self.client.get(reverse('sale_detail', args=[sale.pk])), 'Linha de origem a conferir', count=2)
        row, = sale_shortfalls(unique, actor=self.actor)
        self.assertEqual((row['item_id'], row['item_sku']), (unique.items.get().pk, self.product.sku))
        self.assertFalse(SaleMovementOrigin.objects.exists())
