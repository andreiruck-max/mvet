from decimal import Decimal as D
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.company_context import CompanyScope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.products.models import CompanyProductPolicy, Product, ProductComposition
from .models import StockBalance, StockOperation
from .services import reverse as undo, transfer_batch
from .tests import DAY, StockFixtures


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroStockTests(StockFixtures, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults=dict(active=True, cnpj='11222333000181',
            cutover_date=DAY, name='Agro teste', default_stock_location=self.loc, default_markup=20))
        self.primary = self.op(reason='Histórico exclusivo da Mercadovet')
        self.actor._mvet_company_scope = CompanyScope((2,))
        self.client.force_login(self.actor)
        self.select('2')

    def select(self, company):
        session = self.client.session
        session['company_selection'] = company
        session.save()

    def position(self, owner=2, location=None, product=None):
        row = StockBalance.objects.get(company_id=owner, location=location or self.loc, product=product or self.p)
        return row.quantity, row.value, row.average_cost

    def undo(self, operation):
        data = dict(actor=self.actor, operation_id=operation.pk, company_id=2,
                    key=uuid4(), date=DAY, reason='Estorno no titular')
        reversal = undo(**data)
        self.assertEqual(undo(**data), reversal)

    def test_manual_history_and_valuation(self):
        data = dict(inventory_company='2', key=uuid4(), product=self.p.pk, location=self.loc.pk,
                    quantity=3, cost='7.123456', date=DAY, reason='Recebimento local', kind='RECEIPT')
        url = reverse('operation_new')
        self.assertContains(self.client.get(url), 'inventory_company')
        for _ in range(2):
            self.assertEqual(self.client.post(url, data).status_code, 302)
        first = StockOperation.objects.get(company_id=2)
        self.assertEqual(self.position(), (3, D('21.370368'), D('7.123456')))
        self.op(company_id=2, quantity=D('3'), cost=D('8.876544'))
        self.assertEqual(self.position(), (6, 48, 8))
        self.assertEqual(self.position(1), (10, 50, 5))
        self.assertEqual(self.client.get(reverse('operation_detail', args=[self.primary.pk])).status_code, 404)
        detail = self.client.get(reverse('operation_detail', args=[first.pk]))
        self.assertContains(detail, '0,0000 / 3,0000')
        self.assertNotContains(detail, '10,0000 / 13,0000')
        listing = reverse('operations')
        self.assertNotContains(self.client.get(listing), self.primary.reason)
        self.assertContains(self.client.get(listing, {'location':self.loc.pk}), first.reason)
        self.assertNotContains(self.client.get(listing, {'location':self.full.pk}), first.reason)
        self.assertEqual(self.client.post(url, dict(data, inventory_company=1)).status_code, 409)
        self.select('1')
        self.assertEqual(self.client.post(url, data).status_code, 409)
        self.select('group')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        call_command('check_inventory')

    def test_batch_atomic_and_scoped_reversal(self):
        other = Product.objects.create(name='Segundo', sku='SKU-2')
        self.op(company_id=2, cost=D(9))
        self.op(company_id=2, product_id=other.pk, cost=D(2))
        batch = dict(actor=self.actor, key=uuid4(), company_id=2, date=DAY, reason='Envio',
            location_id=self.loc.pk, target_location_id=self.full.pk,
            items=[(self.p.pk, D(3)), (other.pk, D(4))])
        with self.assertRaises(ValidationError):
            transfer_batch(**dict(batch, items=[(self.p.pk, D(3)), (other.pk, D(11))]))
        self.assertFalse(StockBalance.objects.filter(location=self.full).exists())
        op = transfer_batch(**batch)
        self.assertEqual(transfer_batch(**batch), op)
        self.assertEqual(op.movements.count(), 4)
        self.assertEqual(self.position(location=self.full), (3, 27, 9))
        self.assertEqual(self.position(), (7, 63, 9))
        self.assertEqual(self.fresh().quantity, 20)
        self.undo(op)
        self.assertEqual(self.position(), (10, 90, 9))
        self.assertEqual(self.position(1), (10, 50, 5))
        self.assertEqual(self.position(product=other), (10, 20, 2))
        call_command('check_inventory')

    def test_opening_adjustments_split_transfer_and_kit(self):
        self.op('OPENING', company_id=2, cost=D(12))
        self.op('ADJUST_IN', company_id=2, quantity=D(2), cost=D(12))
        self.op('ADJUST_OUT', company_id=2, quantity=D(2))
        corrected = self.op('REVALUE', company_id=2, quantity=D(0), cost=D(14))
        self.assertEqual(self.position(), (10, 140, 14))
        self.undo(corrected)
        transfer = self.op('TRANSFER', company_id=2, quantity=D(2), target_location_id=self.full.pk)
        self.assertEqual(self.position(location=self.full), (2, 24, 12))
        self.undo(transfer)
        target = Product.objects.create(name='Unidade', sku='UND')
        split = self.op('SPLIT', company_id=2, quantity=D(1), target_quantity=D(6), target_product_id=target.pk)
        self.assertEqual(self.position(product=target), (6, 12, 2))
        self.undo(split)
        kit = Product.objects.create(name='Par', sku='KIT', kind='KIT')
        ProductComposition.objects.create(kit=kit, component=self.p, quantity=2)
        issue = self.op('KIT_ISSUE', product_id=kit.pk, company_id=2, quantity=D(3))
        self.assertEqual(self.position(), (4, 48, 12))
        with self.assertRaises(ValidationError):
            self.op('ISSUE', company_id=2, quantity=D(5))
        kit.components.all().delete()
        self.undo(issue)
        response = self.client.get(reverse('product_detail', args=[kit.pk]))
        self.assertEqual([op.kind for op in response.context['page']], ['REVERSAL', 'KIT_ISSUE'])
        self.assertContains(response, reverse('operation_detail', args=[issue.pk]))
        self.assertEqual(self.client.post(reverse('product_remove', args=[kit.pk]),
                                         {'inventory_company':2}).status_code, 302)
        self.assertFalse(Product.objects.get(pk=kit.pk).active)
        self.assertEqual(self.position(), (10, 120, 12))
        self.assertEqual(self.position(1), (10, 50, 5))
        call_command('check_inventory')

    def test_restricted_transfer_and_lookup(self):
        self.op(company_id=2, cost=D(9))
        user = User.objects.create_user('estoque-agro')
        user._mvet_company_scope = CompanyScope((2,))
        grant = UserCompanyAccess.objects.create(user=user, company_id=2,
            rules={'core.operate_stock':True, 'core.view_stock':True, 'core.transfer_stock':True})
        self.client.force_login(user)
        self.select('2')
        row = self.client.get(reverse('product_lookup'), {'q':self.p.sku}).json()['results'][0]
        self.assertNotIn('cost', row)
        self.assertEqual((D(row['quantity']), D(row['sale_price'])), (10, D('10.80')))
        with self.assertRaises(PermissionDenied):
            self.op(company_id=2, actor=user)
        with self.assertRaises(PermissionDenied):
            self.op('TRANSFER', actor=user, target_location_id=self.full.pk)
        op = self.op('TRANSFER', actor=user, company_id=2, target_location_id=self.full.pk)
        self.assertNotContains(self.client.get(reverse('operation_detail', args=[op.pk])), 'Custo unitário')
        grant.active = False
        grant.save()
        with self.assertRaises(PermissionDenied):
            self.op('TRANSFER', actor=user, company_id=2, key=op.key, target_location_id=self.full.pk)

    def test_catalog_policies_kits_and_valuation(self):
        self.op(company_id=2, quantity=D(4), cost=D(8))
        Product.objects.filter(pk=self.p.pk).update(minimum=50, fixed_sale_price=444)
        url = reverse('agro_inventory')
        page = self.client.get(url)
        self.assertEqual(page.context['stock_total'], 32)
        self.assertEqual(page.context['page'][0].list_price, D('9.60'))
        self.assertNotContains(page, '444,00')
        detail = reverse('product_detail', args=[self.p.pk])
        response = self.client.get(detail)
        self.assertEqual(response.context['product'].owner_average, 8)
        self.assertEqual(response.context['product'].commercial_minimum, 0)
        self.assertEqual(self.client.post(detail, dict(inventory_company=2, minimum='4')).status_code, 302)
        self.assertEqual(self.fresh().minimum, 50)
        self.assertEqual(self.client.get(url, {'low':1}).context['page'][0].pk, self.p.pk)
        self.assertEqual(self.client.post(reverse('product_new'), dict(inventory_company=2, sku='PAIR',
            name='Duas unidades', kind='KIT', unit='UN', minimum=1, active='on')).status_code, 302)
        kit = Product.objects.get(sku='PAIR')
        self.assertEqual(kit.minimum, 0)
        self.assertEqual(kit.company_policies.get(company_id=2).minimum, 1)
        components = reverse('components', args=[kit.pk])
        self.assertEqual(self.client.post(components, {'inventory_company':2, 'form-TOTAL_FORMS':1,
            'form-INITIAL_FORMS':0, 'form-0-component':self.p.pk, 'form-0-quantity':2}).status_code, 302)
        page = self.client.get(url, {'kind':'KIT', 'positive':1, 'sort':'-quantity'})
        row = page.context['page'][0]
        self.assertEqual((row.stock_quantity, row.stock_cost, row.list_price), (2, 16, D('19.20')))
        self.assertEqual(page.context['stock_total'], 32)
        self.assertEqual(self.client.get(reverse('product_detail', args=[kit.pk])).context['available'], 2)
        data = self.client.get(reverse('product_lookup'), {'q':kit.sku, 'location':self.loc.pk}).json()
        item = data['results'][0]
        self.assertEqual((D(item['quantity']), D(item['cost']), D(item['sale_price'])), (2, 16, D('19.20')))
        self.assertFalse(self.client.get(url, {'kind':'KIT', 'positive':1, 'location':self.full.pk}).context['page'])

    def test_shared_catalog_requires_grants_and_keeps_history(self):
        user = User.objects.create_user('catalogo')
        rules = {'core.'+key:True for key in ('operate_stock','view_stock','manage_products',
                                               'manage_stock_catalogs','remove_products')}
        UserCompanyAccess.objects.create(user=user, company_id=2, rules=rules)
        self.client.force_login(user)
        self.select('2')
        edit = reverse('product_edit', args=[self.p.pk])
        remove = reverse('product_remove', args=[self.p.pk])
        brand = reverse('named', args=['marcas'])
        data = dict(inventory_company=2, sku=self.p.sku, name='Compartilhado', kind='SIMPLE',
                    unit='UN', minimum=3, active='on')
        for path in [edit, remove, brand, reverse('product_inactivate', args=[self.p.pk])]:
            self.assertEqual(self.client.post(path, data).status_code, 403)
        local = reverse('product_detail', args=[self.p.pk])
        self.assertEqual(self.client.post(local, data).status_code, 302)
        self.assertEqual(self.fresh().minimum, 0)
        self.assertEqual(CompanyProductPolicy.objects.get(company_id=2).minimum, 3)
        grant = UserCompanyAccess.objects.create(user=user, company_id=1, rules=rules)
        for kind in ('marcas','categorias','locais'):
            url = reverse('named', args=[kind])
            self.assertEqual(self.client.post(url,dict(inventory_company=2, name='Teste',active='on')).status_code,302)
            self.assertContains(self.client.get(url), 'Teste')
        from apps.products.models import Brand, ProductCategory
        data.update(brand=Brand.objects.get(name='Teste').pk, category=ProductCategory.objects.get(name='Teste').pk)
        self.assertEqual(self.client.get(edit).context['form'].initial['minimum'], 3)
        self.assertEqual(self.client.post(edit, data).status_code, 302)
        self.assertEqual(self.fresh().name, 'Compartilhado')
        filters = dict(brand=data['brand'], category=data['category'], unit='UN')
        self.assertContains(self.client.get(reverse('agro_inventory'), filters), 'Compartilhado')
        self.assertNotContains(self.client.get(reverse('agro_inventory'), dict(filters, unit='KG')), 'Compartilhado')
        self.assertContains(self.client.post(edit, dict(data, unit='KG')), 'Tipo e unidade')
        self.assertEqual(self.client.post(remove, data).status_code, 302)
        self.assertFalse(self.fresh().active)
        self.assertEqual(self.position(1), (10, 50, 5))
        unused = Product.objects.create(sku='LIVRE', name='Sem uso')
        self.assertEqual(self.client.post(reverse('product_remove',args=[unused.pk]), data).status_code,302)
        self.assertFalse(Product.objects.filter(pk=unused.pk).exists())
        grant.rules = {'core.operate_stock': True, 'core.manage_products': True}
        grant.save()
        self.select('1')
        self.assertEqual(self.client.post(remove, dict(data, inventory_company=1)).status_code,403)

    def test_stock_exports_match_owner_filters_and_cost_access(self):
        from io import BytesIO
        from unittest.mock import patch
        from zipfile import ZipFile
        from apps.reporting import pdf_layout
        self.op(company_id=2, quantity=D('3'), cost=D('27.50'))
        self.op(company_id=2, location_id=self.full.pk, cost=D('99'))
        CompanyProductPolicy.objects.create(company_id=2, product=self.p, fixed_sale_price=D('72.35'))
        filters = {'location':self.loc.pk, 'q':self.p.sku, 'positive':'1'}
        xlsx = reverse('report_export', args=['stock', 'xlsx'])
        pdf = reverse('report_export', args=['stock', 'pdf'])
        with ZipFile(BytesIO(self.client.get(xlsx, filters).content)) as book:
            sheet = book.read('xl/worksheets/sheet1.xml').decode()
            self.assertIn('Agro teste', sheet)
            self.assertIn('11222333000181', sheet)
            self.assertIn('82.5', sheet)
            self.assertIn('72.35', sheet)
        with patch.object(pdf_layout, 'dataset_table', wraps=pdf_layout.dataset_table) as rendered:
            response = self.client.get(pdf, filters)
        self.assertTrue(response.content.startswith(b'%PDF-'))
        main = next(c.args[0] for c in rendered.call_args_list if c.args[0].title == 'ESTOQUE MVET')
        self.assertEqual(main.rows, [[self.p.sku, self.p.name, 3, D('27.50'), D('82.50'), 'UN', D('72.35')]])
        user = User.objects.create_user('leitor-agro')
        grant = UserCompanyAccess.objects.create(user=user, company_id=2, rules={'core.view_stock':True})
        self.client.force_login(user)
        self.select('2')
        self.assertEqual(self.client.get(xlsx).status_code, 403)
        grant.rules['core.export_stock'] = True
        grant.save()
        with ZipFile(BytesIO(self.client.get(xlsx, filters).content)) as book:
            sheet = book.read('xl/worksheets/sheet1.xml').decode()
            self.assertNotIn('CUSTO', sheet)
            self.assertNotIn('82.5', sheet)

    def test_batch_form_and_reversal_are_bound_to_current_company(self):
        self.op(company_id=2, cost=D(6))
        url = reverse('transfer_batch')
        data = {'key':uuid4(), 'date':DAY, 'location':self.loc.pk, 'target_location':self.full.pk,
                'inventory_company':2, 'reason':'Transferência física de teste', 'form-TOTAL_FORMS':1,
                'form-INITIAL_FORMS':0, 'form-0-product':self.p.pk, 'form-0-quantity':'3'}
        self.assertContains(self.client.get(url), 'inventory_company')
        self.assertEqual(self.client.post(url, dict(data, inventory_company=1)).status_code,409)
        response = self.client.post(url, data)
        op = StockOperation.objects.get(kind='TRANSFER')
        detail = reverse('operation_detail', args=[op.pk])
        self.assertRedirects(response, detail)
        self.assertEqual(self.position(location=self.full), (3, 18, 6))
        reversal = dict(key=uuid4(), date=DAY, reason='Corrigir remessa')
        self.assertEqual(self.client.post(detail, reversal).status_code,409)
        self.assertEqual(self.client.post(detail, dict(reversal, inventory_company=2)).status_code,302)
        self.assertEqual(self.position(), (10, 60, 6))
        self.assertEqual(self.position(1), (10, 50, 5))

    def test_catalog_when_all_depots_are_inactive_and_empty(self):
        from .models import StockLocation
        Company.objects.filter(pk=2).update(default_stock_location=None)
        StockLocation.objects.update(active=False)
        self.assertContains(self.client.get(reverse('agro_inventory')), self.p.name)
        self.assertEqual(self.client.get(reverse('agro_inventory'), {'brand':'-'}).status_code,400)

    def test_company_cannot_replay_other_company_key(self):
        with self.assertRaises(ValidationError):
            self.op(company_id=2, key=self.primary.key, reason=self.primary.reason)
        self.assertFalse(StockOperation.objects.filter(company_id=2).exists())

    def test_shared_depot_protection_and_inactivation(self):
        data = dict(inventory_company=2, name='Depósito principal')
        loc = reverse('named_edit', args=['locais', self.loc.pk])
        self.assertContains(self.client.post(loc, data), 'outro estoque padrão')
        self.loc.refresh_from_db()
        self.assertTrue(self.loc.active)
        self.assertEqual(self.client.post(loc, dict(data, active='on')).status_code,302)
        self.loc.refresh_from_db()
        self.assertEqual(self.loc.name, data['name'])
        self.assertEqual(self.client.post(reverse('product_inactivate', args=[self.p.pk]), data).status_code,302)
        self.assertFalse(self.fresh().active)
        self.assertEqual(self.position(1), (10, 50, 5))
        self.assertContains(self.client.get(reverse('agro_inventory'), {'status':'inactive'}), self.p.name)
