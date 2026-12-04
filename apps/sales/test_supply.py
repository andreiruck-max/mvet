from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from threading import Barrier
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, close_old_connections, connections, transaction
from django.db.models import Sum
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.company_context import CompanyScope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.finance.models import FinancialEntry, FinancialTitle
from apps.inventory.models import StockMovement
from apps.purchases import services as purchases
from apps.purchases.models import Supplier
from .models import SaleSupplyAllocation
from .recovery import recover_sale
from .services import cancel
from .supply import allocate_supply, reverse_supply
from .tests import Fixture


class SupplyFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.agro = Company.objects.get_or_create(pk=2, defaults={'name': 'Agro sintética', 'active': False})[0]
        self.sale = self.confirmed(items=[(self.product.pk, D(14))])
        self.issue = self.sale.stock_operation.movements.get()

    def allocation(self, **changes):
        fields = dict(actor=self.actor, sale_id=self.sale.pk, movement_id=self.issue.pk,
                      supplier_id=self.agro.pk, quantity=D('1.5'), reference='Origem A', key=uuid4())
        fields.update(changes)
        return allocate_supply(**fields)


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class SupplyTests(SupplyFixture, TestCase):
    def test_partial_origins_replay_external_purchase_and_explicit_reversal(self):
        key = uuid4()
        before = (StockMovement.objects.count(), FinancialTitle.objects.count(), FinancialEntry.objects.count())
        first = self.allocation(key=key)
        self.assertEqual(self.allocation(key=key).pk, first.pk)
        with self.assertRaises(ValidationError):
            self.allocation(key=key, quantity=D(2))
        with self.assertRaisesMessage(ValidationError, 'referência'):
            self.allocation(reference='  origem A ')
        self.allocation(reference='Origem B', quantity=D('2.5'))
        with self.assertRaisesMessage(ValidationError, 'Quantidade maior'):
            self.allocation(quantity=D('0.0001'), reference='Outra origem')
        self.assertEqual((StockMovement.objects.count(), FinancialTitle.objects.count(), FinancialEntry.objects.count()), before)
        date = timezone.localdate()
        supplier = Supplier.objects.create(legal_name='Fornecedor externo sintético')
        data = dict(supplier=supplier, document='900', series='1', date=date, location=self.location,
                    discount=D(0), freight=D(0), other_costs=D(0), notes='')
        purchase = purchases.save_draft(actor=self.actor, key=uuid4(), data=data, items=[(self.product.pk, D(8), D(7))],
                                        installments=[(date, D(56), '')])
        purchase = purchases.confirm(actor=self.actor, purchase_id=purchase.pk, revision=purchase.revision)
        purchases.receive(actor=self.actor, purchase_id=purchase.pk, date=date, revision=purchase.revision)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, D(4))
        self.assertEqual(SaleSupplyAllocation.objects.aggregate(q=Sum('quantity'))['q'], D(4))
        args = dict(actor=self.actor, sale_id=self.sale.pk, allocation_id=first.pk, reason='Rever documento', key=uuid4())
        reversal = reverse_supply(**args)
        self.assertEqual(reverse_supply(**args).pk, reversal.pk)
        self.assertEqual(reversal.quantity, D('-1.5'))
        self.allocation(reference='Origem A', quantity=D('1.5'))
        self.assertEqual(SaleSupplyAllocation.objects.aggregate(q=Sum('quantity'))['q'], D(4))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.cmv, D(70))

    def test_cancel_and_recovery_preserve_only_the_old_history(self):
        first = self.allocation()
        sale = cancel(actor=self.actor, sale_id=self.sale.pk, reason='Teste')
        with self.assertRaisesMessage(ValidationError, 'já estornada'):
            reverse_supply(actor=self.actor, sale_id=sale.pk, allocation_id=first.pk, reason='Envio antigo', key=uuid4())
        self.client.force_login(self.actor)
        url = reverse('sale_supply', args=[sale.pk])
        self.assertContains(self.client.get(url), 'Saída estornada')
        sale = recover_sale(actor=self.actor, sale_id=sale.pk, revision=sale.revision, key=uuid4(),
                            fees=sale.fees, reason='Recuperar no teste')
        with self.assertRaises(ValidationError):
            self.allocation()
        second = self.allocation(movement_id=sale.stock_operation.movements.get().pk, quantity=D(4))
        self.assertEqual(first.consumption_id, second.consumption_id)
        self.assertNotEqual(first.movement_id, second.movement_id)
        html = self.client.get(url)
        self.assertContains(html, 'Aguardando fornecimento documentado', count=1)
        self.assertContains(html, 'Saída estornada', count=1)

    def test_scope_and_database_enforce_source(self):
        self.actor._mvet_company_scope = CompanyScope((1,), group=True)
        with self.assertRaises(PermissionDenied):
            self.allocation()
        del self.actor._mvet_company_scope
        with self.assertRaises(PermissionDenied):
            self.allocation(supplier_id=1)
        UserCompanyAccess.objects.create(user=self.operator, company_id=1, rules={'core.view_sales': True, 'core.view_stock': True})
        self.client.force_login(self.operator)
        url = reverse('sale_supply', args=[self.sale.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {}).status_code, 403)
        grant = UserCompanyAccess.objects.get(user=self.operator)
        grant.rules['core.allocate_sale_origin'] = True
        grant.save()
        self.assertNotContains(self.client.get(url), self.agro.name)
        with self.assertRaises(PermissionDenied):
            self.allocation(actor=self.operator)
        with self.settings(COMPANY_CONTEXT_ENABLED=False), self.assertRaises(PermissionDenied):
            self.allocation()
        sale2 = self.confirmed(invoice_number='101')
        common = dict(movement=self.issue, supplier=self.agro, quantity=D(1), reference='Direto', actor=self.actor)
        wrong = sale2.items.get().consumptions.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            SaleSupplyAllocation.objects.create(consumption=wrong, key=uuid4(), **common)
        source = self.sale.items.get().consumptions.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            SaleSupplyAllocation.objects.create(consumption=source, key=uuid4(), **{**common, 'quantity': D(5)})
        entry = self.allocation()
        with self.assertRaises(DatabaseError), transaction.atomic():
            SaleSupplyAllocation.objects.filter(pk=entry.pk).update(quantity=D(1))


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class SupplyConcurrencyTests(SupplyFixture, TransactionTestCase):
    def test_database_limit_also_serializes_independent_inserts(self):
        barrier = Barrier(2)
        source = self.sale.items.get().consumptions.get()
        fields = dict(movement_id=self.issue.pk, consumption_id=source.pk, actor_id=self.actor.pk,
                      supplier_id=self.agro.pk, quantity=D(3))

        def save(index):
            close_old_connections()
            try:
                with transaction.atomic():
                    barrier.wait(timeout=10)
                    SaleSupplyAllocation.objects.create(**fields, key=uuid4(), reference=f'Referência {index}')
                return True
            except IntegrityError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(save, (1, 2))), [False, True])
        self.assertEqual(SaleSupplyAllocation.objects.aggregate(q=Sum('quantity'))['q'], D(3))

    def test_simultaneous_declarations_cannot_use_the_same_shortfall_twice(self):
        barrier = Barrier(2)
        actor_id = self.actor.pk

        def submit(index):
            close_old_connections()
            try:
                actor = User.objects.get(pk=actor_id)
                barrier.wait(timeout=10)
                self.allocation(actor=actor, quantity=D(3), reference=f'Origem {index}')
                return True
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(submit, (1, 2))), [False, True])
        self.assertEqual(SaleSupplyAllocation.objects.aggregate(q=Sum('quantity'))['q'], D(3))
