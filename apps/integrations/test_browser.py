import os
from unittest import skipUnless
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from apps.sales.tests import Fixture
from apps.sales.models import Sale
from .models import BlingConnection
from .services import stage
from .tests import payload, ISSUER


@skipUnless(os.environ.get('MVET_BROWSER_TESTS') == '1', 'Browser acceptance enabled in CI')
@override_settings(STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class BlingBrowser(Fixture, StaticLiveServerTestCase):
    def test_calendar_series_customer_defaults_and_negative_sale(self):
        from pathlib import Path
        from playwright.sync_api import sync_playwright
        from .models import InvoiceImport
        connection=BlingConnection.objects.create(pk=1,issuer=ISSUER)
        data=payload(contato={'nome':'Cliente demonstrativo'})
        data['itens'][0]['quantidade']='12'
        row=stage(actor=self.actor,connection=connection,payload=data)
        InvoiceImport.objects.create(connection=connection,external_id='2000',series='2',number='12',fingerprint='synthetic')
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(self.live_server_url+'/integracoes/bling/')
            page.evaluate('''() => { window.pickerCalls=0; const native=HTMLInputElement.prototype.showPicker;
                HTMLInputElement.prototype.showPicker=function(){window.pickerCalls++;return native.call(this);}; }''')
            page.locator('#id_start').click(position={'x':25,'y':15})
            self.assertGreater(page.evaluate('window.pickerCalls'),0)
            page.keyboard.press('Escape')
            page.get_by_label('Série',exact=True).select_option('1')
            page.get_by_role('button',name='Filtrar',exact=True).click()
            self.assertEqual(page.get_by_role('link',name='12 / 2',exact=True).count(),0)
            self.assertTrue(page.get_by_text('Cliente demonstrativo',exact=True).is_visible())
            captures=Path('artifacts');captures.mkdir(exist_ok=True)
            page.screenshot(path=str(captures/'review-package-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
            page.screenshot(path=str(captures/'review-package-mobile.png'),full_page=True)
            page.set_viewport_size({'width':1440,'height':1000})
            page.get_by_role('link',name='123 / 1',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            self.assertEqual(modal.locator('#id_tax_rule').input_value(),str(self.rule.pk))
            modal.locator('#id_channel').select_option(str(self.channel.pk))
            modal.locator('#id_location').select_option(str(self.location.pk))
            modal.get_by_role('button',name='Conferir e confirmar venda',exact=True).click()
            page.get_by_text('Venda confirmada no MVet. Nenhuma alteração foi enviada ao Bling.',exact=True).wait_for()
            self.assertEqual(errors,[]);browser.close()
        self.product.refresh_from_db();self.assertEqual(self.product.quantity,-2)
        self.assertEqual(Sale.objects.get(invoice_number='123').cmv,60)

    def test_review_alias_deductions_and_local_confirmation(self):
        from playwright.sync_api import sync_playwright
        connection = BlingConnection.objects.create(pk=1, issuer=ISSUER)
        data = payload(); data.pop('finalidade'); data['tipoNota'] = ''; data['itens'][0]['codigo'] = 'EXT-DEMO'
        row = stage(actor=self.actor, connection=connection, payload=data)
        client = Client(); client.force_login(self.actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={'width': 1440, 'height': 1050})
            context.add_cookies([{'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': self.live_server_url}])
            page = context.new_page(); errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + '/integracoes/bling/')
            link = page.get_by_role('link', name='123 / 1', exact=True)
            self.assertTrue(page.get_by_role('link', name='Relatório de vendas', exact=True).is_visible())
            from pathlib import Path
            captures = Path('artifacts'); captures.mkdir(exist_ok=True)
            page.screenshot(path=str(captures / 'bling-compact-desktop.png'), full_page=True)
            print('BLING_LAYOUT', page.locator('.bling-page').evaluate('(el) => Array.from(el.children).map(c => [c.tagName, c.className, c.getBoundingClientRect().y, c.getBoundingClientRect().height])'))
            self.assertLess(link.bounding_box()['y'], 700)
            link.click()
            modal=page.frame_locator('#action-modal-frame')
            self.assertEqual(modal.locator('#id_discount').input_value(), '0,00')
            self.assertFalse(modal.locator('#id_tax_override').is_visible())
            self.assertFalse(modal.locator('#id_tax_reason').is_visible())
            page.screenshot(path=str(captures / 'bling-review-desktop.png'), full_page=True)
            page.set_viewport_size({'width': 390, 'height': 844})
            self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
            page.screenshot(path=str(captures / 'bling-review-mobile.png'), full_page=True)
            page.set_viewport_size({'width': 1440, 'height': 1050})
            modal.get_by_text('Vínculo pendente', exact=True).wait_for()
            modal.locator('main summary').click()
            modal.get_by_label('Item da nota:', exact=True).select_option('EXT-DEMO')
            self.assertEqual(modal.locator('#id_alias-unit').count(), 0)
            modal.get_by_role('searchbox', name='Produto', exact=True).fill('TEST-1')
            modal.get_by_role('button', name='TEST-1 · Produto teste', exact=True).click()
            modal.get_by_role('button', name='Salvar vínculo', exact=True).click()
            modal.get_by_text('Código vinculado. Confira os produtos antes de confirmar a venda.', exact=True).wait_for()
            modal.locator('#id_channel').select_option(str(self.channel.pk))
            modal.locator('#id_location').select_option(str(self.location.pk))
            modal.locator('#id_tax_rule').select_option(str(self.rule.pk))
            for field in ['discount', 'shipping_paid', 'fees', 'difal', 'commission_manual_total', 'other_costs']:
                modal.locator('#id_' + field).fill('0')
            modal.get_by_role('button', name='Adicionar taxa extra', exact=True).click()
            modal.get_by_label('Taxa / descrição:', exact=True).fill('MDR')
            modal.get_by_label('Valor (R$):', exact=True).click()
            modal.get_by_label('Valor (R$):', exact=True).press_sequentially('200')
            self.assertEqual(modal.locator('#id_reviewed').count(), 0)
            self.assertEqual(modal.locator('#id_purpose_reviewed').count(), 0)
            modal.get_by_role('button', name='Conferir e confirmar venda', exact=True).click()
            page.get_by_text('Venda confirmada no MVet. Nenhuma alteração foi enviada ao Bling.', exact=True).wait_for()
            self.assertFalse(page.locator('#action-modal').is_visible())
            self.assertEqual(errors, [])
            browser.close()
        sale = Sale.objects.get(invoice_number='123')
        self.assertEqual(sale.cmv, 10); self.assertEqual(sale.extra_costs_total, 2)
        self.product.refresh_from_db(); self.assertEqual(self.product.quantity, 8)

    def test_period_query_fetches_sixty_notes_with_one_click(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from playwright.sync_api import sync_playwright
        from django.utils import timezone
        pages = []
        def batch(**kwargs):
            self.assertEqual(kwargs['source_status'], 56)
            number = kwargs['page']; pages.append(number)
            return SimpleNamespace(page=number, processed=5 if number <= 12 else 0,
                errors=1 if number == 2 else 0, has_more=number <= 12, message='')
        client = Client(); client.force_login(self.actor)
        with patch('apps.integrations.views.bling.sync_page', side_effect=batch), sync_playwright() as pw:
            browser = pw.chromium.launch(); context = browser.new_context()
            context.add_cookies([{'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': self.live_server_url}])
            page = context.new_page(); page.goto(self.live_server_url + '/integracoes/bling/')
            page.locator('#id_start').fill(str(timezone.localdate()))
            page.locator('#id_end').fill(str(timezone.localdate()))
            self.assertEqual(page.locator('#id_source_status').input_value(), '56')
            self.assertFalse(page.locator('#id_page').is_visible())
            page.get_by_role('button', name='Buscar notas do período', exact=True).click()
            page.get_by_text('Busca concluída. 60 notas consultadas; 1 pendências. Nenhuma venda foi confirmada.', exact=True).wait_for()
            self.assertEqual(pages, list(range(1, 14)))
            self.assertTrue(page.get_by_role('link', name='Ver notas consultadas e pendências').is_visible())
            browser.close()
        self.assertFalse(Sale.objects.exists())

    def test_period_query_pause_and_error_resume_same_page(self):
        import json
        from playwright.sync_api import sync_playwright
        from django.utils import timezone
        pages = []
        client = Client(); client.force_login(self.actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(); context = browser.new_context()
            context.add_cookies([{'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': self.live_server_url}])
            page = context.new_page()
            def respond(route):
                # Multipart body contains the hidden page value.
                body = route.request.post_data
                number = int(body.split('name="page"\r\n\r\n')[1].split('\r\n')[0])
                pages.append(number)
                if len(pages) == 1:
                    page.locator('#bling-stop').click()
                    batch = dict(page=1, processed=5, errors=0, has_more=True, blocked=False, next_page=2, message='')
                elif len(pages) == 2:
                    batch = dict(page=2, processed=1, errors=1, has_more=True, blocked=True, next_page=2, message='Limite atingido')
                else:
                    batch = dict(page=2, processed=3, errors=0, has_more=False, blocked=False, next_page=None, message='')
                route.fulfill(status=200, content_type='application/json', body=json.dumps(batch))
            page.route('**/integracoes/bling/consultar/', respond)
            page.goto(self.live_server_url + '/integracoes/bling/')
            page.locator('#id_start').fill(str(timezone.localdate()))
            page.locator('#id_end').fill(str(timezone.localdate()))
            page.locator('#id_source_status').select_option('5')
            page.locator('#bling-start').click()
            page.get_by_text('Busca interrompida. 5 notas consultadas; 0 pendências. Nenhuma venda foi confirmada.', exact=True).wait_for()
            self.assertEqual(pages, [1])
            page.get_by_role('button', name='Retomar busca', exact=True).click()
            page.get_by_text('Limite atingido', exact=False).wait_for()
            page.get_by_role('button', name='Retomar busca', exact=True).click()
            page.get_by_text('Busca concluída. 8 notas consultadas; 0 pendências. Nenhuma venda foi confirmada.', exact=True).wait_for()
            self.assertEqual(pages, [1, 2, 2])
            browser.close()

    def test_purchase_draft_import_and_no_side_effect_before_confirmation(self):
        from playwright.sync_api import sync_playwright
        from django.urls import reverse
        from apps.purchases.models import Supplier, Purchase
        from apps.finance.models import FinancialTitle
        from .test_purchase_import import incoming, SUPPLIER
        from .purchase_services import stage as stage_purchase
        connection=BlingConnection.objects.create(pk=1,issuer=ISSUER)
        Supplier.objects.create(legal_name='Fornecedor sintético',document=SUPPLIER)
        invoice=stage_purchase(actor=self.actor,connection=connection,payload=incoming())
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page()
            page.goto(self.live_server_url+reverse('purchases'))
            page.get_by_role('link',name='Importar do Bling',exact=True).click()
            page.get_by_role('link',name='123 / 1',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.get_by_role('button',name='Rejeitar nota',exact=True).click()
            page.locator('#action-modal').wait_for(state='hidden')
            self.assertEqual(page.get_by_role('link',name='123 / 1',exact=True).count(),0)
            page.locator('#status').select_option('rejected')
            page.get_by_role('button',name='Filtrar',exact=True).click()
            page.get_by_role('link',name='123 / 1',exact=True).click()
            modal.get_by_role('button',name='Reabrir nota',exact=True).click()
            modal.locator('#id_location').select_option(str(self.location.pk))
            self.assertEqual(modal.locator('#id_products-0-product').input_value(),str(self.product.pk))
            self.assertEqual(modal.locator('#id_reviewed').count(),0)
            self.assertTrue(modal.locator('html').evaluate('(el)=>el.scrollWidth <= window.innerWidth'))
            modal.get_by_role('button',name='Importar rascunho de compra',exact=True).click()
            modal.get_by_role('button',name='Confirmar compra',exact=True).wait_for()
            page.screenshot(path='artifacts/purchase-review-modal.png',full_page=True)
            browser.close()
        self.assertEqual(Purchase.objects.get().status,'DRAFT')
        self.assertFalse(FinancialTitle.objects.exists())
        self.product.refresh_from_db();self.assertEqual(self.product.quantity,10)

    def test_bulk_ignore_and_reopen_selected_invoices(self):
        from playwright.sync_api import sync_playwright
        from django.urls import reverse
        from .models import InvoiceImport
        connection=BlingConnection.objects.create(pk=1,issuer=ISSUER)
        invoice=stage(actor=self.actor,connection=connection,payload=payload())
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+reverse('bling_queue'))
            page.get_by_label('Selecionar página',exact=True).check()
            page.get_by_role('button',name='Ignorar / modificar em massa',exact=True).click()
            page.get_by_role('button',name='Revisar alterações',exact=True).click()
            from pathlib import Path
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/bling-bulk-preview.png',full_page=True)
            page.get_by_role('button',name='Aplicar nas 1 notas',exact=True).click()
            page.get_by_text('1 notas atualizadas. Estoque e financeiro não foram movimentados.',exact=True).wait_for()
            self.assertEqual(page.get_by_role('link',name='123 / 1',exact=True).count(),0)
            page.locator('#status').select_option('IGNORED');page.get_by_role('button',name='Filtrar',exact=True).click()
            page.locator('input[name="selected"]').check()
            page.get_by_role('button',name='Ignorar / modificar em massa',exact=True).click()
            page.locator('#id_action').select_option('reopen')
            page.get_by_role('button',name='Revisar alterações',exact=True).click()
            page.get_by_role('button',name='Aplicar nas 1 notas',exact=True).click()
            page.get_by_text('1 notas atualizadas. Estoque e financeiro não foram movimentados.',exact=True).wait_for()
            page.get_by_role('link',name='123 / 1',exact=True).wait_for()
            browser.close()
        invoice.refresh_from_db();self.assertEqual(invoice.status,'PENDING')

    def test_purchase_new_product_and_financial_only_item(self):
        from playwright.sync_api import sync_playwright
        from django.urls import reverse
        from apps.purchases.models import Supplier, Purchase
        from apps.products.models import Product
        from apps.expenses.models import ChartOfAccount
        from .test_purchase_import import incoming, SUPPLIER
        from .purchase_services import stage as stage_purchase
        from pathlib import Path
        connection=BlingConnection.objects.create(pk=1,issuer=ISSUER)
        Supplier.objects.create(legal_name='Fornecedor sintético',document=SUPPLIER)
        group=ChartOfAccount.objects.create(code='04',name='Estrutura e manutenção',nature='OPERATING',postable=False)
        category=ChartOfAccount.objects.create(code='04.01',name='Embalagens sintéticas',nature='OPERATING',parent=group)
        ChartOfAccount.objects.create(code='04.02',name='Reparos',nature='OPERATING',parent=group)
        data=incoming(valorNota='110',parcelas=[]);data['itens'][0]['codigo']=''
        data['itens'].append(dict(data['itens'][0],descricao='Caixas sintéticas',quantidade=1,valor=10))
        invoice=stage_purchase(actor=self.actor,connection=connection,payload=data)
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(self.live_server_url+reverse('bling_purchase_detail',args=[invoice.pk]))
            page.locator('#id_location').select_option(str(self.location.pk))
            page.locator('#id_products-0-mode').select_option('NEW')
            page.locator('#id_products-0-new_sku').fill('NEW-BROWSER')
            page.locator('#id_products-0-new_name').fill('Produto com nome local')
            page.locator('#id_products-1-mode').select_option('NONSTOCK')
            from playwright.sync_api import expect
            from datetime import timedelta
            competence = (invoice.issued_on.replace(day=28) + timedelta(days=4)).replace(day=1)
            date_field = page.locator('#id_products-1-expense_date')
            expect(date_field).to_have_value(invoice.issued_on.isoformat())
            date_field.fill(competence.isoformat())
            search=page.locator('#id_products-1-category-search')
            select=page.locator('#id_products-1-category')
            expect(select.locator('optgroup')).to_have_attribute('label','04 · Estrutura e manutenção')
            search.fill('embalagens sinteticas')
            expect(select.locator('option')).to_have_count(2)
            select.select_option(str(category.pk))
            search.fill('sem correspondencia')
            expect(select).to_have_value(str(category.pk))
            expect(page.locator('[data-category-status]').nth(1)).to_contain_text('0 categoria(s)')
            search.fill('manutencao')
            expect(select.locator('option')).to_have_count(3)
            search.fill('04.02')
            expect(select.locator('option')).to_have_count(3)
            search.fill('')
            expect(select).to_have_value(str(category.pk))
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/bling-purchase-mixed-desktop.png',full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
            control=page.locator('#id_products-0-new_name').bounding_box()
            self.assertGreaterEqual(control['x'],0)
            self.assertLessEqual(control['x']+control['width'],390)
            page.screenshot(path='artifacts/bling-purchase-mixed-mobile.png',full_page=True)
            self.assertEqual(page.locator('#id_reviewed').count(),0)
            page.get_by_role('button',name='Importar rascunho de compra',exact=True).click()
            page.get_by_text('Rascunho importado.',exact=False).wait_for()
            self.assertEqual(errors,[]);browser.close()
        p=Purchase.objects.get();self.assertEqual(p.total,110)
        self.assertEqual(p.items.get(moves_stock=False).nonstock_total,10)
        self.assertEqual(p.items.get(moves_stock=False).expense_date,competence)
        self.assertIsNone(p.items.get(moves_stock=True).expense_date)
        self.assertTrue(Product.objects.filter(sku='NEW-BROWSER',name='Produto com nome local').exists())

    def test_purchase_inline_supplier_and_targeted_item_discount(self):
        from pathlib import Path
        from decimal import Decimal
        from playwright.sync_api import sync_playwright
        from django.urls import reverse
        from apps.purchases.models import Supplier, Purchase
        from .test_purchase_import import incoming, SUPPLIER
        from .purchase_services import stage as stage_purchase
        connection=BlingConnection.objects.create(pk=1,issuer=ISSUER)
        data=incoming(valorNota='190',parcelas=[])
        data['contato'].update(telefone='4500000000',email='fornecedor@example.com')
        data['itens'].append(dict(data['itens'][0],codigo='PROMO',descricao='Outro produto'))
        invoice=stage_purchase(actor=self.actor,connection=connection,payload=data)
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+reverse('bling_purchase_detail',args=[invoice.pk]))
            page.locator('#id_create_supplier').check()
            self.assertEqual(page.locator('#id_new_supplier-legal_name').input_value(),'Fornecedor sintético')
            self.assertEqual(page.locator('#id_new_supplier-document').input_value(),SUPPLIER)
            self.assertEqual(page.locator('#id_new_supplier-email').input_value(),'fornecedor@example.com')
            page.locator('#id_new_supplier-legal_name').fill('Fornecedor conferido')
            self.assertEqual(page.locator('#id_products-1-discount').input_value(),'0,00')
            page.locator('#id_location').select_option(str(self.location.pk))
            for i in range(2):page.locator(f'#id_products-{i}-product').select_option(str(self.product.pk))
            page.locator('#id_products-0-discount').click();page.locator('#id_products-0-discount').press_sequentially('1000')
            self.assertEqual(page.locator('#id_reviewed').count(),0)
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/purchase-supplier-discount.png',full_page=True)
            page.get_by_role('button',name='Importar rascunho de compra',exact=True).click()
            page.get_by_text('Rascunho importado.',exact=False).wait_for()
            browser.close()
        purchase=Purchase.objects.get()
        self.assertEqual(purchase.total,Decimal('190'))
        self.assertEqual(list(purchase.items.values_list('allocated_total',flat=True)),[Decimal('90'),Decimal('100')])
        self.assertEqual(Supplier.objects.get().legal_name,'Fornecedor conferido')

    def test_stock_comparison_preview_and_catalog_creation(self):
        from unittest.mock import patch
        from decimal import Decimal
        from pathlib import Path
        from playwright.sync_api import sync_playwright
        from apps.products.models import Product
        self.company.default_stock_location = self.location
        self.company.save()
        def remote(path, **kwargs):
            if path.startswith('/depositos'):
                return {'data': [{'id': 42, 'descricao': 'Depósito Bling sintético', 'situacao': 1}]}
            is_new = path == '/produtos/100' or 'NEW-UI' in path
            data = {'id': 100 if is_new else 99, 'codigo': 'NEW-UI' if is_new else self.product.sku,
                    'nome': 'Produto novo sintético' if is_new else self.product.name,
                    'preco': Decimal('9.10'), 'tipo': 'P', 'formato': 'S', 'situacao': 'A', 'unidade': 'UN'}
            if path.startswith('/produtos?'): return {'data': [data]}
            if path.startswith('/produtos/'): return {'data': data}
            if path.startswith('/estoques/saldos/42'):
                return {'data': [{'produto': {'id': 100 if '100' in path else 99}, 'saldoFisicoTotal': 7}]}
            raise AssertionError(path)
        for n in range(6):
            Product.objects.create(sku=f'UNMATCHED-{n}', name='Produto sem vínculo sintético', unit='UN', kind='SIMPLE')
        client = Client(); client.force_login(self.actor)
        with patch('apps.integrations.bling.read', side_effect=remote) as remote_mock, sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={'width': 1440, 'height': 1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + '/estoque/conferir-bling/')
            page.locator('#id_location').select_option(str(self.location.pk))
            page.locator('#id_deposit').select_option('42')
            page.get_by_role('button', name='Consultar Bling e comparar').click()
            page.get_by_text('Consulta salva em', exact=False).wait_for()
            calls = remote_mock.call_count
            page.locator('#id_match').select_option('missing')
            page.wait_for_url('**match=missing')
            self.assertEqual(page.get_by_text('SKU não encontrado no Bling.', exact=True).count(), 6)
            self.assertEqual(page.get_by_text('Corrigir diferença', exact=True).count(), 0)
            page.locator('#id_match').select_option('found')
            page.wait_for_url('**match=found')
            self.assertEqual(page.get_by_text('SKU não encontrado no Bling.', exact=True).count(), 0)
            self.assertEqual(remote_mock.call_count, calls)
            page.locator('#id_differences').check()
            page.wait_for_url('**differences=on')
            page.locator('#id_differences').uncheck()
            page.wait_for_url('**differences=')
            self.assertEqual(remote_mock.call_count, calls)
            page.get_by_text('Corrigir diferença', exact=True).click()
            page.get_by_label('Motivo', exact=True).fill('Preço conferido')
            page.get_by_role('button', name='Revisar correção').click()
            page.get_by_role('button', name='Confirmar correção no MVET').click()
            page.get_by_text('Correção concluída.', exact=False).wait_for()
            page.get_by_text('Consulta salva em', exact=False).wait_for()
            calls = remote_mock.call_count
            page.reload()
            page.get_by_text('Consulta salva em', exact=False).wait_for()
            self.assertEqual(remote_mock.call_count, calls)
            page.locator('#id_scope').select_option('quantity')
            page.wait_for_url('**scope=quantity')
            self.assertEqual(page.get_by_role('columnheader', name='Preço MVet', exact=True).count(), 0)
            self.assertEqual(remote_mock.call_count, calls)
            page.locator('#bling-select-page').check()
            page.get_by_label('Motivo do lote', exact=True).fill('Saldos conferidos em lote')
            page.get_by_role('button', name='Revisar selecionados', exact=True).click()
            page.get_by_role('button', name='Confirmar correção em massa no MVET', exact=True).click()
            page.get_by_text('Lote finalizado.', exact=False).wait_for()
            page.get_by_role('link', name='Voltar à consulta salva', exact=True).click()
            page.get_by_text('Consulta salva em', exact=False).wait_for()
            self.assertEqual(page.locator('#id_scope').input_value(), 'quantity')
            captures = Path('artifacts'); captures.mkdir(exist_ok=True)
            page.screenshot(path=str(captures/'bling-stock-desktop.png'), full_page=True)
            page.set_viewport_size({'width': 390, 'height': 844})
            self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
            page.set_viewport_size({'width': 1440, 'height': 1000})
            page.get_by_role('link', name='Cadastrar produto do Bling', exact=True).click()
            page.locator('#id_location').select_option(str(self.location.pk))
            page.locator('#id_deposit').select_option('42')
            page.locator('#id_search').select_option('sku')
            page.locator('#id_q').fill('NEW-UI')
            page.get_by_role('button', name='Buscar produtos no Bling').click()
            page.get_by_role('link', name='Cadastrar no MVet', exact=True).click()
            page.locator('#id_reason').fill('Cadastro conferido')
            page.get_by_role('button', name='Confirmar cadastro no MVet').click()
            page.get_by_text('Produto NEW-UI cadastrado no MVet.', exact=True).wait_for()
            browser.close()
        self.product.refresh_from_db()
        self.assertEqual(self.product.fixed_sale_price, Decimal('9.10'))
        self.assertEqual(Product.objects.get(sku='NEW-UI').quantity, 0)

    def test_automatic_schedule_configuration_does_not_start_http_import(self):
        from pathlib import Path
        from playwright.sync_api import sync_playwright, expect
        from .models import BlingSchedule
        BlingConnection.objects.create(pk=1, issuer=ISSUER, tokens='synthetic')
        client=Client();client.force_login(self.actor)
        output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page()
            page.goto(self.live_server_url+'/integracoes/bling/automaticas/')
            page.locator('#sale_enabled').check()
            page.locator('#sale_interval_hours').fill('2')
            page.get_by_role('button',name='Salvar vendas',exact=True).click()
            expect(page.locator('#sale_enabled')).to_be_checked()
            expect(page.locator('#sale_interval_hours')).to_have_value('2')
            expect(page.locator('#purchase_enabled')).not_to_be_checked()
            page.screenshot(path=str(output/'bling-schedule-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'bling-schedule-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            browser.close()
        self.assertTrue(BlingSchedule.objects.get(kind='SALE').enabled)
        from .models import ImportRun
        self.assertFalse(ImportRun.objects.exists())

    def test_purchase_with_wrong_buyer_cannot_be_imported_from_the_review_popup(self):
        from django.urls import reverse
        from playwright.sync_api import sync_playwright, expect
        from .purchase_services import stage as stage_purchase, BUYER_ERROR
        from .test_purchase_buyer import enriched, invoice_document, OTHER
        from .test_purchase_import import incoming
        connection = BlingConnection.objects.create(pk=1, issuer=ISSUER)
        data = incoming()
        stage_purchase(actor=self.actor, connection=connection,
            payload=enriched(data,invoice_document(data,f'<CNPJ>{OTHER}</CNPJ>')))
        client = Client(); client.force_login(self.actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('bling_purchase_queue'))
            page.get_by_role('link',name='123 / 1',exact=True).click()
            modal = page.frame_locator('#action-modal-frame')
            expect(modal.get_by_text(BUYER_ERROR,exact=True)).to_be_visible()
            expect(modal.get_by_role('button',name='Importar rascunho de compra')).to_have_count(0)
            expect(modal.get_by_role('button',name='Atualizar dados do Bling')).to_be_visible()
            browser.close()

    def test_own_purchase_tax_preview_import_and_confirm(self):
        from pathlib import Path
        from . import purchase_services
        from .test_purchase_import import SUPPLIER, incoming
        from apps.purchases.models import Purchase, Supplier
        from playwright.sync_api import sync_playwright
        supplier=Supplier.objects.create(legal_name='Fornecedor sintético',document=SUPPLIER)
        connection=BlingConnection.objects.create(pk=1,issuer=ISSUER)
        row=purchase_services.stage(actor=self.actor,connection=connection,payload=incoming(valorNota='110',
            _xml_discounts={'total':'0','items':['0'],'tax_items':[{'ncm':'85437092','ipi':'10'}]}))
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(self.live_server_url+f'/integracoes/bling/compras/{row.pk}/')
            page.locator('[name="supplier"]').select_option(str(supplier.pk))
            page.locator('[name="location"]').select_option(str(self.location.pk))
            page.locator('[name="st_by_ncm"]').fill('85437092=20,00')
            self.assertEqual(page.locator('[name="reviewed"]').count(), 0)
            self.assertEqual(page.locator('[name="taxes_reviewed"]').count(), 0)
            # Source parcel is a synthetic R$100; reconcile with the explicit IPI.
            page.locator('[name="installments-0-amount"]').fill('110,00')
            page.get_by_role('button',name='Calcular prévia dos custos',exact=True).click()
            page.locator('#acquisition-preview').wait_for()
            self.assertIn('130,00',page.locator('#acquisition-preview').inner_text())
            page.get_by_role('button',name='Importar rascunho de compra',exact=True).click()
            page.get_by_role('button',name='Confirmar compra',exact=True).click()
            page.get_by_text('Compra confirmada. Parcelas registradas; estoque aguarda recebimento.',exact=True).wait_for()
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/purchase-tax-preview-confirmed.png',full_page=True)
            href=page.get_by_role('link',name='Registrar obrigação fiscal',exact=True).get_attribute('href')
            page.goto(self.live_server_url+href)
            page.get_by_label('Credor fiscal / favorecido:').fill('Fisco sintético')
            page.get_by_label('Vencimento:',exact=True).fill(str(row.issued_on))
            page.get_by_role('button',name='Registrar obrigação fiscal',exact=True).click()
            page.get_by_role('heading',name='ST externo · compra 123/1',exact=True).wait_for()
            self.assertEqual(errors,[])
            browser.close()
        purchase=Purchase.objects.get()
        self.assertEqual((purchase.company_id,purchase.total,purchase.acquisition_total),(1,110,130))
        self.assertEqual(purchase.installments.get().amount,110)

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_agro_selected_sale_bulk_preview(self):
        from django.urls import reverse
        from playwright.sync_api import sync_playwright
        from apps.accounts.company_context import CompanyScope
        from apps.core.models import Company
        issuer = '12345678000299'
        Company.objects.update_or_create(pk=2, defaults={'cnpj': issuer, 'active': True})
        self.actor._mvet_company_scope = CompanyScope((2,))
        conn = BlingConnection.objects.create(pk=2, company_id=2, issuer=issuer)
        document = payload()
        document['chaveAcesso'] = document['chaveAcesso'].replace(ISSUER, issuer)
        row = stage(actor=self.actor, connection=conn, payload=document)
        client = Client()
        client.force_login(self.actor)
        session = client.session
        session['company_selection'] = '2'
        session.save()
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={'width': 1440, 'height': 1000})
            context.add_cookies([{'name': 'sessionid', 'value': client.cookies['sessionid'].value,
                                  'url': self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('bling_queue'))
            page.get_by_label('Selecionar página', exact=True).check()
            page.get_by_role('button', name='Ignorar / modificar em massa', exact=True).click()
            page.get_by_role('button', name='Revisar alterações', exact=True).click()
            page.get_by_role('button', name='Aplicar nas 1 notas', exact=True).click()
            page.get_by_text('1 notas atualizadas. Estoque e financeiro não foram movimentados.', exact=True).wait_for()
            browser.close()
        row.refresh_from_db()
        self.assertEqual(row.status, 'IGNORED')
        self.assertFalse(Sale.objects.exists())
