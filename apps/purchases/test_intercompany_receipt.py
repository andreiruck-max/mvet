from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.core.models import Company
from apps.finance.models import FinancialEntry, FinancialTitle
from apps.finance.services import create_purchase_titles
from apps.inventory.models import StockMovement
from . import services
from .models import Purchase, Supplier
from .tests import Fixture


class IntercompanyReceiptTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.other = Company.objects.update_or_create(
            pk=2, defaults={'active': False, 'cnpj': '22222222000122'},
        )[0]

    def test_internal_stock_invoice_cannot_use_third_party_purchase_workflow(self):
        self.supplier.document = '22.222.222/0001-22'
        self.supplier.save()
        purchase = self.draft()
        for attempt in (services.confirm, services.confirm_and_receive, services.confirm_and_receive):
            arguments = {'date': self.date} if attempt is services.confirm_and_receive else {}
            with self.assertRaisesMessage(ValidationError, 'fornecimento entre empresas'):
                attempt(actor=self.buyer, purchase_id=purchase.pk, revision=purchase.revision, **arguments)
        purchase.refresh_from_db()
        self.assertEqual((purchase.status, purchase.receipt_id), ('DRAFT', None))
        with self.assertRaisesMessage(ValidationError, 'Confirme a compra'):
            create_purchase_titles(purchase, self.admin)
        self.assertFalse(StockMovement.objects.exists())
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertFalse(FinancialEntry.objects.exists())

    def test_known_external_purchase_preserves_receipt_and_payable(self):
        self.supplier.document = '33333333000133'
        self.supplier.save()
        purchase = self.draft()
        services.confirm_and_receive(actor=self.buyer, purchase_id=purchase.pk, revision=purchase.revision, date=self.date)
        self.assertEqual(StockMovement.objects.get().quantity, Decimal(10))
        self.assertEqual(FinancialTitle.objects.get().amount, Decimal(50))
        self.assertFalse(FinancialEntry.objects.exists())

    def test_internal_nonstock_expense_remains_payable_but_mixed_document_requires_ownership(self):
        from uuid import uuid4
        self.supplier.document = self.other.cnpj
        self.supplier.save()
        expense = dict(product_id=None, name='Serviço sintético', moves_stock=False, quantity=Decimal(1), unit_cost=Decimal(20))
        stock = dict(product_id=self.product.pk, moves_stock=True, quantity=Decimal(1), unit_cost=Decimal(5))
        for number, items, total in [('503', [expense], 20), ('504', [expense, stock], 25)]:
            purchase = services.save_draft(actor=self.admin, key=uuid4(), data=self.data(document=number),
                                           items=items, installments=[(self.date, Decimal(total), '')])
            arguments = dict(actor=self.admin, purchase_id=purchase.pk, revision=purchase.revision, date=self.date)
            if len(items) == 1:
                services.confirm_and_receive(**arguments)
            else:
                with self.assertRaisesMessage(ValidationError, 'fornecimento entre empresas'):
                    services.confirm_and_receive(**arguments)
        self.assertEqual(FinancialTitle.objects.get().amount, Decimal(20))
        self.assertFalse(StockMovement.objects.exists())

    def test_snapshot_and_direct_post_prevent_reclassification_by_editing_supplier(self):
        self.supplier.document = self.other.cnpj
        self.supplier.save()
        purchase = self.draft()
        self.supplier.document = ''
        self.supplier.save()
        self.client.force_login(self.admin)
        detail = reverse('purchase_detail', args=[purchase.pk])
        page = self.client.get(detail)
        self.assertContains(page, 'Fornecimento entre empresas')
        self.assertNotContains(page, 'Confirmar compra e recebimento')
        self.assertContains(page, 'Editar rascunho')
        self.client.post(reverse('purchase_confirm_receive', args=[purchase.pk]),
                         {'date': self.date, 'revision': purchase.revision})
        with self.assertRaisesMessage(DatabaseError, 'group stock invoice'), transaction.atomic():
            Purchase.objects.filter(pk=purchase.pk).update(status='ORDERED', supplier_document_snapshot='')
        purchase.refresh_from_db()
        self.assertEqual((purchase.status, purchase.supplier_document_snapshot), ('DRAFT', self.other.cnpj))
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertFalse(StockMovement.objects.exists())

        # An explicit correction of the supplier of a manual draft is still possible.
        external = Supplier.objects.create(legal_name='Fornecedor externo', document='33333333000133')
        services.save_draft(actor=self.admin, key=purchase.key, purchase_id=purchase.pk, revision=purchase.revision,
                            data=self.data(supplier=external), items=[(self.product.pk, Decimal(10), Decimal(5))],
                            installments=[(self.date, Decimal(50), '')])
        purchase.refresh_from_db()
        self.assertEqual(purchase.supplier_document_snapshot, external.document)
        self.assertFalse(services.is_internal_stock_purchase(purchase))

    def test_newly_identified_group_supplier_blocks_an_open_receipt_and_preserves_history(self):
        self.supplier.document = '33333333000133'
        self.supplier.save()
        received = self.received(document='501')
        ordered = self.ordered(document='502')
        Company.objects.create(name='Outra empresa sintética', active=False, cnpj=self.supplier.document)
        with self.assertRaisesMessage(ValidationError, 'fornecimento entre empresas'):
            services.receive(actor=self.buyer, purchase_id=ordered.pk, revision=ordered.revision, date=self.date)
        ordered.refresh_from_db()
        self.assertEqual((ordered.status, ordered.receipt_id), ('ORDERED', None))
        again = services.confirm_and_receive(actor=self.admin, purchase_id=received.pk, revision=0, date=self.date)
        self.assertEqual(again.receipt_id, received.receipt_id)
        self.assertEqual((StockMovement.objects.count(), FinancialTitle.objects.count()), (1, 2))
        services.cancel(actor=self.admin, purchase_id=received.pk, reason='Estorno sintético')
        self.assertEqual(StockMovement.objects.count(), 2)
