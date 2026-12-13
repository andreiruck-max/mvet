from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.company_context import CompanyScope
from apps.core.models import Company
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockMovement
from apps.purchases.models import Purchase
from apps.sales.models import Sale
from apps.sales.tests import Fixture
from . import bling, services, purchase_services
from .models import BlingConnection, PurchaseInvoiceImport
from .test_purchase_import import incoming
from .tests import ISSUER, payload


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroReviewTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        issuer = '12345678000299'
        Company.objects.update_or_create(pk=2, defaults={'cnpj': issuer, 'active': True})
        primary = BlingConnection.objects.create(pk=1, issuer=ISSUER)
        self.other = services.stage(actor=self.actor, connection=primary, payload=payload())
        self.other_purchase = purchase_services.stage(actor=self.actor, connection=primary, payload=incoming())
        conn = BlingConnection.objects.create(pk=2, company_id=2, issuer=issuer, tokens='synthetic')
        self.actor._mvet_company_scope = CompanyScope((2,))
        self.outgoing = payload(contato={'nome': 'Cliente Agro'})
        self.outgoing['chaveAcesso'] = self.outgoing['chaveAcesso'].replace(ISSUER, issuer)
        self.entry = incoming()
        self.entry['itens'][0]['valor'] = '102.3066666667'
        self.sale = services.stage(actor=self.actor, connection=conn, payload=self.outgoing)
        self.buy = purchase_services.stage(actor=self.actor, connection=conn, payload=self.entry)
        self.client.force_login(self.actor)
        self.select('2')

    def select(self, company):
        session = self.client.session
        session['company_selection'] = company
        session.save()

    def test_review_refresh_and_no_posting(self):
        count = StockMovement.objects.count()
        for kind, queue, invoice, document, label in [
            ('venda', 'bling_queue', self.sale, self.outgoing, 'Cliente Agro'),
            ('compra', 'bling_purchase_queue', self.buy, self.entry, '102.3066666667'),
        ]:
            url = reverse('bling_agro_review', args=[kind, invoice.pk])
            self.assertContains(self.client.get(reverse(queue)), url)
            page = self.client.get(url)
            self.assertContains(page, label)
            if kind == 'compra':
                self.assertContains(page, '102.306667')
            with patch.object(bling, 'read', return_value={'data': document}) as remote:
                self.assertRedirects(self.client.post(url, {'bling_company': '2'}), url)
                remote.assert_called_once_with('/nfe/1000', company_id=2)
            self.assertEqual(type(invoice).objects.count(), 2)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(Purchase.objects.exists())
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(StockMovement.objects.count(), count)

    def test_other_company_group_and_stale_tab(self):
        with patch.object(bling, 'read') as remote:
            for kind, obj in [('venda', self.other), ('compra', self.other_purchase)]:
                url = reverse('bling_agro_review', args=[kind, obj.pk])
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, {'bling_company': '2'}).status_code, 404)
            url = reverse('bling_agro_review', args=['venda', self.sale.pk])
            self.select('1')
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {'bling_company': '2'}).status_code, 409)
            self.select('group')
            self.assertEqual(self.client.get(url).status_code, 403)
            remote.assert_not_called()

    def test_mismatched_buyer_hides_commercial_details(self):
        self.buy.buyer_check = PurchaseInvoiceImport.BuyerCheck.MISMATCH
        self.buy.save()
        page = self.client.get(reverse('bling_agro_review', args=['compra', self.buy.pk]))
        self.assertContains(page, 'Compradora divergente')
        self.assertNotContains(page, '102.3066666667')
        self.assertNotContains(page, 'Fornecedor sintético')

    def test_read_permission_does_not_grant_refresh_or_purchases(self):
        from django.contrib.auth.models import User
        from apps.accounts.models import UserCompanyAccess
        user = User.objects.create_user('agro-review')
        grant = UserCompanyAccess.objects.create(user=user, company_id=2, rules={'core.review_bling': True})
        self.client.force_login(user)
        self.select('2')
        url = reverse('bling_agro_review', args=['venda', self.sale.pk])
        page = self.client.get(url)
        self.assertContains(page, 'Cliente Agro')
        self.assertNotContains(page, 'Consultar novamente')
        with patch.object(bling, 'read') as remote:
            self.assertEqual(self.client.post(url, {'bling_company': '2'}).status_code, 403)
            remote.assert_not_called()
        purchase = reverse('bling_agro_review', args=['compra', self.buy.pk])
        self.assertEqual(self.client.get(purchase).status_code, 403)
        grant.active = False
        grant.save()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_error_is_visible_in_sales_queue_and_foreign_response_is_ignored(self):
        self.sale.status = 'ERROR'
        self.sale.error = 'Revisão necessária'
        self.sale.save()
        self.assertContains(self.client.get(reverse('bling_queue')), 'Revisão necessária')
        url = reverse('bling_agro_review', args=['venda', self.sale.pk])
        with patch.object(bling, 'read', return_value={'data': dict(self.outgoing, id=9999)}):
            self.assertRedirects(self.client.post(url, {'bling_company': '2'}), url)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.error, 'Revisão necessária')
        self.assertEqual(type(self.sale).objects.count(), 2)
