from io import BytesIO
from zipfile import ZipFile

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company, AuditLog
from apps.products.models import CompanyProductPolicy, Product
from apps.purchases.models import Purchase
from apps.sales.tests import Fixture
from .models import StockBalance, StockMovement, StockOperation


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroPlanningTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.agro = Company.objects.update_or_create(pk=2, defaults={
            'name': 'Agro teste', 'active': True, 'cnpj': '11222333000181',
            'default_stock_location': self.location,
        })[0]
        self.url = reverse('agro_purchase_planning')
        self.primary = reverse('purchase_planning')
        self.client.force_login(self.actor)
        self.select('2')
        CompanyProductPolicy.objects.create(company=self.agro, product=self.product, minimum=9)
        StockBalance.objects.create(company=self.agro, product=self.product, location=self.location, quantity=3)

    def select(self, company):
        session = self.client.session
        session['company_selection'] = company
        session.save()

    def test_minimum_negative_balance_and_independent_filters(self):
        other = Product.objects.create(sku='OTHER', name='Outro', minimum=99)
        response = self.client.get(self.url, {'history_days': 17})
        self.assertContains(response, 'Produto teste')
        from urllib.parse import urlencode
        link = reverse('product_detail', args=[self.product.pk]) + '?' + urlencode(
            {'next': response.wsgi_request.get_full_path(), 'origin_company':2}, safe='/')
        self.assertContains(response, link.replace('&', '&amp;'))
        self.assertEqual(self.client.get(link).status_code, 200)
        self.assertNotContains(response, 'Outro')
        row, = response.context['page'].object_list
        self.assertEqual(row['suggested'], 6)
        StockBalance.objects.create(company=self.agro, product=other, location=self.location, quantity=-2)
        response = self.client.get(self.url, {'q': 'OTHER'})
        self.assertEqual(response.context['page'][0]['suggested'], 2)
        self.assertEqual(self.client.get(self.primary).status_code, 403)
        self.select('1')
        self.assertEqual(self.client.get(link).status_code, 409)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        response = self.client.get(self.primary)
        self.assertEqual(response.context['form'].cleaned_data['history_days'], 30)
        self.assertEqual(response.context['page'][0]['suggested'], 99)
        self.select('group')
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_exports_permissions_issuer_and_no_movements(self):
        self.client.force_login(self.operator)
        self.select('2')
        rules = {'core.view_stock': True, 'core.view_purchase_reports': True}
        grant = UserCompanyAccess.objects.create(user=self.operator, company=self.agro, rules=rules)
        self.assertNotContains(self.client.get(self.url), 'Exportar Excel')
        self.assertEqual(self.client.get(self.url, {'export': 'pdf'}).status_code, 403)
        grant.rules['core.export_purchases'] = True
        grant.save()
        before = list(StockMovement.objects.values_list('pk', flat=True))
        response = self.client.get(self.url, {'export': 'xlsx', 'scope': 'selected', 'product': self.product.pk})
        self.assertEqual(response.status_code, 200)
        with ZipFile(BytesIO(response.content)) as book:
            self.assertIn(b'FF14532D', book.read('xl/styles.xml'))
            sheet = book.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'Agro teste', sheet)
            self.assertIn(self.agro.cnpj.encode(), sheet)
        self.assertTrue(self.client.get(self.url, {'export': 'pdf'}).content.startswith(b'%PDF'))
        self.assertEqual(AuditLog.objects.filter(operation='export_report', entity_id='2').count(), 2)
        self.assertEqual(list(StockMovement.objects.values_list('pk', flat=True)), before)
        self.assertFalse(Purchase.objects.exists())
        grant.rules['core.view_stock'] = False
        grant.save()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_sales_demand_ignores_primary_and_reversed_operations(self):
        today = timezone.localdate()
        for company, quantity, cancelled in [(1, 50, False), (2, 13, False), (2, 7, True)]:
            sale = StockOperation.objects.create(company_id=company, kind='SALE_OUT', date=today,
                                                 reason='Venda sintética', actor=self.actor)
            StockMovement.objects.create(company_id=company, operation=sale, product=self.product,
                location=self.location, quantity=-quantity, value=0, unit_cost=0,
                before_quantity=quantity + 3, after_quantity=3, before_value=0, after_value=0,
                before_average=0, after_average=0)
            if cancelled:
                StockOperation.objects.create(company_id=company, kind='SALE_RETURN', date=today,
                    reversal_of=sale, reason='Cancelamento sintético', actor=self.actor)
        result = self.client.get(self.url, {'history_days': 30, 'coverage_days': 31})
        row = result.context['page'][0]
        self.assertEqual((row['sold'], row['suggested']), (13, 11))

    def test_explicit_primary_permission_shows_only_primary_planning(self):
        self.client.force_login(self.operator)
        self.select('1')
        UserCompanyAccess.objects.create(user=self.operator, company_id=1,
            rules={'core.view_stock': True, 'core.view_purchase_reports': True})
        response = self.client.get(self.primary)
        self.assertContains(response, self.primary)
        self.assertNotContains(response, self.url)
        self.assertNotContains(response, 'Exportar Excel')
