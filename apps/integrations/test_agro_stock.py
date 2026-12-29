from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.company_context import CompanyScope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.inventory.models import InventoryReconciliation, StockBalance, StockMovement
from apps.inventory.reconciliation import reconcile
from apps.inventory.services import execute
from apps.inventory.spreadsheet import snapshot_from_xlsx
from apps.inventory.test_spreadsheet import workbook
from apps.products.models import CompanyProductPolicy, Product
from apps.sales.tests import Fixture
from . import stock_comparison as service
from .models import BlingComparisonCache, BlingStockCorrection


@override_settings(COMPANY_CONTEXT_ENABLED=True, BLING_NETWORK_ENABLED=False)
class AgroStockTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.agro = Company.objects.update_or_create(pk=2, defaults={
            'active': True, 'name': 'Agro teste', 'cnpj': '11222333000181',
            'default_stock_location': self.location, 'default_markup': D(25),
        })[0]
        self.company.default_stock_location = self.location
        self.company.save()
        self.client.force_login(self.actor)
        self.select(2)
        self.sheet = workbook([['SKU','Produto','Quantidade','Custo médio','Unidade'],
                               [self.product.sku,'Teste','7','8','UN']])
        self.raw = snapshot_from_xlsx(self.sheet, location=self.location)
        self.primary = list(StockBalance.objects.filter(company_id=1).values())

    def select(self, company):
        session = self.client.session
        session['company_selection'] = str(company)
        session.save()
        self.actor._mvet_company_scope = CompanyScope((company,))

    def upload(self, company=2):
        response = self.client.post(reverse('inventory_reconcile'), {
            'inventory_company': company, 'mode':'current', 'location':self.location.pk,
            'file':SimpleUploadedFile('estoque.xlsx', self.sheet)})
        self.assertContains(response, 'Aplicar conciliação no MVet')
        return dict(inventory_company=company, action='apply', token=response.context['token'])

    def apply(self, raw=None, company=2):
        args = dict(actor=self.actor, raw=raw or self.raw, company_id=company)
        preview = reconcile(**args)
        return reconcile(**args, commit=True, expected_revision=preview['revision'])

    def test_preview_switch_replay_and_independent_digest(self):
        post = self.upload()
        url = reverse('inventory_reconcile')
        self.assertFalse(InventoryReconciliation.objects.exists())
        self.select(1)
        self.assertEqual(self.client.post(url, post).status_code, 409)
        self.select(2)
        self.assertTrue(self.client.post(url, post).context['report']['committed'])
        self.assertTrue(self.apply()['already_applied'])
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 1)
        self.assertEqual(list(StockBalance.objects.filter(company_id=1).values()), self.primary)
        self.select(1)
        self.apply(company=1)
        self.assertEqual(InventoryReconciliation.objects.count(), 2)
        self.product.refresh_from_db()
        self.assertEqual((self.product.quantity, self.product.value), (14, 112))
        call_command('check_inventory')

    def test_historical_stale_preview_and_new_sku(self):
        raw = snapshot_from_xlsx(workbook([['SKU','Produto','Quantidade','Custo médio'],
            [self.product.sku,'Teste','7','8'], ['NOVA','Novo','3','5']]),
            location=self.location, mode='historical', base_date=timezone.localdate()-timedelta(days=1))
        preview = reconcile(actor=self.actor, company_id=2, raw=raw)
        execute(actor=self.actor, company_id=2, key=uuid4(), date=timezone.localdate(),
                kind='ADJUST_IN', reason='Contagem', product_id=self.product.pk,
                location_id=self.location.pk, quantity=D(2), cost=D(6))
        with self.assertRaises(ValidationError):
            reconcile(actor=self.actor, company_id=2, raw=raw, commit=True, expected_revision=preview['revision'])
        self.apply(raw)
        balance = StockBalance.objects.get(company_id=2, product=self.product)
        self.assertEqual((balance.quantity,balance.value), (9,68))
        self.assertEqual(Product.objects.get(sku='NOVA').balances.get().company_id, 2)
        self.assertEqual(list(StockBalance.objects.filter(company_id=1).values()), self.primary)

    def test_price_count_and_permissions(self):
        self.apply()
        url = reverse('agro_inventory')
        response = self.client.get(url)
        self.assertEqual(response.context['page'][0].list_price, 10)
        edit = reverse('product_pricing', args=[self.product.pk])
        self.assertEqual(self.client.post(edit, dict(inventory_company=2, markup=50, minimum=4,
            fixed_sale_price='14.50')).status_code, 302)
        self.assertEqual(self.client.get(url).context['page'][0].list_price, D('14.50'))
        self.product.refresh_from_db()
        self.assertIsNone(self.product.fixed_sale_price)
        count = reverse('product_count', args=[self.product.pk,self.location.pk])
        token = self.client.get(count).context['form'].initial['snapshot']
        data = dict(inventory_company=2, snapshot=token, counted=4, reason='Conferência')
        for _ in range(2):
            self.assertEqual(self.client.post(count, data).status_code, 302)
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 4)
        self.assertEqual(list(StockBalance.objects.filter(company_id=1).values()), self.primary)
        self.client.force_login(self.operator)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, rules={'core.view_stock': True})
        self.select(2)
        self.assertNotContains(self.client.get(url), 'Custo médio')
        for name in ['inventory_reconcile','bling_stock_comparison','stock_pricing']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.client.force_login(self.actor)
        self.select('group')
        self.assertEqual(self.client.get(url).status_code, 403)

    def remote(self, path, *, company_id=1, method='GET', payload=None):
        self.assertEqual(company_id, self.expected)
        if path.startswith('/depositos'):
            return {'data':[{'id':42,'descricao':'Depósito','situacao':1}]}
        if path.startswith('/estoques/saldos'):
            return {'data':[{'produto':{'id':99}, 'saldoFisicoTotal':6}]}
        product = dict(id=99, codigo=self.product.sku, unidade='UN', nome='Teste', preco=12,
                       situacao='A', formato='S', tipo='P')
        if path.startswith('/produtos?'):
            return {'data':[product]}
        self.assertEqual(path, '/produtos/99')
        self.assertEqual(method, 'GET')
        return {'data':product}

    def test_bling_cache_token_and_corrections(self):
        self.apply()
        url = reverse('bling_stock_comparison')
        args = dict(location=self.location.pk, deposit=42, q=self.product.sku, refresh=1)
        with patch('apps.integrations.bling.read', side_effect=self.remote):
            self.expected = 2
            row = self.client.get(url, args, follow=True).context['rows'][0]
            self.assertEqual(D(row['local']['quantity']), 7)
            self.assertEqual(D(row['local']['price']), 10)
            self.select(1)
            self.expected = 1
            self.assertEqual(D(self.client.get(url,args,follow=True).context['rows'][0]['local']['quantity']), 10)
            with self.assertRaises(ValidationError):
                service.decode(self.actor, row['token'])
            self.assertEqual(BlingComparisonCache.objects.count(), 2)
            self.expected = 2
            self.select(2)
            for field in ['quantity','price']:
                token = service.comparison(actor=self.actor, products=[self.product],
                    location=self.location, deposit='42')[0]['token']
                result = service.apply(actor=self.actor, token=token, field=field, direction='mvet', reason='Teste')
                self.assertEqual((result.company_id,result.status), (2,'DONE'))
            self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 6)
            self.assertEqual(CompanyProductPolicy.objects.get(company_id=2).fixed_sale_price, 12)
            self.assertEqual(list(StockBalance.objects.filter(company_id=1).values()), self.primary)
            self.assertFalse(BlingStockCorrection.objects.filter(company_id=1).exists())

    def test_external_write_is_scoped_and_ambiguous_result_is_not_resent(self):
        self.expected = 2
        self.apply()
        attempts = []

        def simulate(path, **kwargs):
            if kwargs.get('method') == 'PATCH':
                attempts.append(kwargs['company_id'])
                raise ValidationError('Resposta perdida')
            return self.remote(path, **kwargs)

        with patch('apps.integrations.bling.read', side_effect=simulate):
            token = service.comparison(actor=self.actor, products=[self.product],
                location=self.location, deposit='42')[0]['token']
            for _ in range(2):
                result = service.apply(actor=self.actor, token=token, field='price', direction='bling', reason='Teste')
                self.assertEqual(result.status, 'UNKNOWN')
            self.assertEqual(attempts, [2])
            self.select(1)
            with self.assertRaises(ValidationError):
                service.bulk_preview(actor=self.actor, tokens=[token], field='price', direction='bling', reason='Teste')

    def test_catalog_import_creates_only_agro_balance(self):
        self.expected = 2

        def simulate(path, **kwargs):
            response = self.remote(path, **kwargs)
            if path == '/produtos/99':
                response['data']['codigo'] = 'NOVO99'
            return response

        with patch('apps.integrations.bling.read', side_effect=simulate):
            token = service.new_product_preview(actor=self.actor, remote_id='99', location=self.location, deposit='42')
            self.select(1)
            with self.assertRaises(ValidationError):
                service.decode_new(self.actor, token)
            self.select(2)
            for _ in range(2):
                product = service.create_product(actor=self.actor, token=token, name='Novo produto',
                    price=D(18), include_stock=True, cost=D(5), reason='Teste')
            self.assertEqual(product.balances.get().company_id, 2)
            self.assertEqual(product.movements.count(), 1)
            self.assertEqual(product.company_policies.get().fixed_sale_price, 18)

    def test_count_operator_cannot_change_prices_or_import_inventory(self):
        self.apply()
        self.client.force_login(self.operator)
        self.select(2)
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_stock':True, 'core.operate_stock':True, 'core.adjust_stock':True})
        url = reverse('product_count',args=[self.product.pk,self.location.pk])
        form = self.client.get(url).context['form']
        self.assertEqual(self.client.post(url, dict(snapshot=form.initial['snapshot'], inventory_company=2,
            counted=5, reason='Contagem')).status_code, 302)
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 5)
        self.assertEqual(self.client.get(reverse('inventory_reconcile')).status_code, 403)
        self.assertEqual(self.client.get(reverse('product_pricing', args=[self.product.pk])).status_code, 403)
        grant.rules['core.adjust_stock'] = False
        grant.save()
        self.assertEqual(self.client.get(url).status_code, 403)
