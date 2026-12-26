from django.test import TestCase
from django.urls import reverse

from . import services
from .models import FinancialTitle
from .tests import Fixture


class StatementDetailTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.day = reverse('financial_day', args=[self.a.pk, self.today.isoformat()])
        self.account = reverse('financial_account', args=[self.a.pk])

    def test_purchase_payment_keeps_installment_and_supplier_snapshot(self):
        purchase = self.purchase()
        title = FinancialTitle.objects.get(purchase_installment__purchase=purchase)
        op = self.settle(title)
        purchase.supplier.legal_name = 'Nome alterado'
        purchase.supplier.save()
        for response in (self.client.get(self.day, {'mode': 'actual'}), self.client.get(self.account)):
            self.assertContains(response, 'Compra F01 · parcela 1', count=1)
            self.assertContains(response, '<div class="muted">Fornecedor</div>', html=True)
            self.assertNotContains(response, 'Nome alterado')
            self.assertContains(response, reverse('financial_operation', args=[op.pk]))

    def test_projected_and_settled_title_with_notes(self):
        title = self.title(description='Frete da compra', counterparty='Transportadora')
        self.assertContains(self.client.get(self.day, {'mode': 'projected'}),
                            '<div class="muted">Transportadora</div>', html=True)
        self.settle(title, notes='PIX da manhã')
        response = self.client.get(self.day)
        self.assertContains(response, 'PIX da manhã')
        self.assertContains(response, 'Transportadora · Frete da compra')

    def test_notes_reversal_and_missing_counterparty(self):
        op = self.settle(self.title(description='Frete de entrega', counterparty='Transportes & Cia'),
                         notes='PIX parcial do lote')
        services.reverse(actor=self.admin, pk=op.pk, date=self.today, reason='Conta incorreta')
        self.settle(self.title(description='Tarifa bancária'))
        response = self.client.get(self.day)
        self.assertContains(response, 'Transportes &amp; Cia · Frete de entrega', count=2)
        self.assertContains(response, 'Conta incorreta')
        self.assertContains(response, 'Tarifa bancária', count=1)
