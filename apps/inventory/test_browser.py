"""Synthetic-data browser acceptance; enabled by MVET_BROWSER_TESTS=1 in CI."""
import os
from pathlib import Path
from unittest import skipUnless
from decimal import Decimal
from django.test import override_settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.contrib.auth.models import User
from django.test import Client
from apps.core.models import Company
from apps.products.models import Product
from .models import StockLocation
from .services import execute
from uuid import uuid4

@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance is enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class BrowserAcceptance(StaticLiveServerTestCase):
    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_agro_inventory_and_scoped_entry(self):
        from django.urls import reverse
        from playwright.sync_api import sync_playwright
        from .models import StockBalance
        Company.objects.get_or_create(pk=1)
        loc = StockLocation.objects.create(name='Depósito comum')
        Company.objects.update_or_create(pk=2, defaults=dict(active=True, name='Agro sintética',
            cnpj='11222333000181', default_stock_location=loc))
        actor = User.objects.create_superuser('agro-stock-ui')
        product = Product.objects.create(sku='AG-06', name='Produto de teste Agro')
        client = Client()
        client.force_login(actor)
        client.post(reverse('company_context'), {'company':'2'})
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,
                                  'url':self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('operation_new'))
            self.assertEqual(page.locator('#stock-form [name=inventory_company]').input_value(), '2')
            page.locator('#id_location').select_option(str(loc.pk))
            page.locator('#id_product_search').fill(product.sku)
            page.get_by_role('button', name=str(product), exact=True).click()
            page.locator('#id_quantity').fill('3')
            # The money widget interprets typed digits as cents.
            cost = page.locator('#id_cost')
            cost.click()
            cost.press_sequentially('800')
            self.assertEqual(cost.input_value(), '8,00')
            page.locator('#id_reason').fill('Entrada exclusiva da Agro')
            page.locator('#stock-form button.primary').click()
            page.get_by_text('Movimento confirmado.', exact=True).wait_for()
            page.goto(self.live_server_url + reverse('agro_inventory'))
            self.assertEqual(page.locator('html').get_attribute('data-company'), '2')
            self.assertIn('24,00', page.locator('tbody').inner_text())
            self.assertEqual(page.locator('.company-banner').evaluate(
                '(el) => getComputedStyle(el).backgroundColor'), 'rgb(20, 83, 45)')
            browser.close()
        row = StockBalance.objects.get(product=product)
        self.assertEqual((row.company_id, row.quantity, row.average_cost, row.value), (2, 3, 8, 24))

    def test_desktop_mobile_and_manual_stock_flow(self):
        from playwright.sync_api import sync_playwright
        company=Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('ui-test-owner')
        p=Product.objects.create(sku='TEST-01',name='Produto de demonstração',minimum=2)
        Product.objects.create(pk=123456, sku='NEED-UI',name='Produto para reposição',minimum=3)
        location=StockLocation.objects.create(name='Local de teste')
        execute(actor=actor,key=uuid4(),kind='OPENING',date=company.cutover_date,reason='Dados sintéticos de teste',product_id=p.pk,location_id=location.pk,quantity=Decimal('10'),cost=Decimal('5'))
        client=Client();client.force_login(actor)
        output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            context=browser.new_context(viewport={'width':1440,'height':1050})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(self.live_server_url+'/estoque/produtos/')
            page.locator('.page-heading').get_by_role('link',name='Relatório de estoque',exact=True).click()
            page.locator('#id_day').fill(company.cutover_date.isoformat())
            page.get_by_role('button',name='Consultar',exact=True).click()
            page.get_by_text('TEST-01',exact=True).first.wait_for()
            with page.expect_download() as download:
                page.get_by_role('button',name='Exportar Excel',exact=True).click()
            self.assertIn(company.cutover_date.isoformat(),download.value.suggested_filename)
            page.get_by_role('button',name='Salvar posição de estoque',exact=True).click()
            page.get_by_text('Posição salva · versão 1',exact=False).first.wait_for()
            page.screenshot(path=str(output/'inventory-history.png'),full_page=True)
            page.goto(self.live_server_url+'/estoque/produtos/')
            page.get_by_role('link',name='Produto de demonstração',exact=True).wait_for()
            self.assertLess(page.locator('.stock-page table').first.bounding_box()['y'],450)
            page.screenshot(path=str(output/'products-desktop.png'),full_page=True)
            self.assertTrue(page.locator('input[type="checkbox"][name="positive"]').is_checked())
            page.goto(self.live_server_url+'/estoque/planejar-compra/')
            page.get_by_role('heading',name='Planejar compra',exact=True).wait_for()
            page.get_by_role('link',name='NEED-UI · Produto para reposição',exact=True).wait_for()
            self.assertEqual(page.locator('tbody tr').count(),1)
            page.locator('#id_need').select_option('all')
            page.get_by_role('link',name='TEST-01 · Produto de demonstração',exact=True).wait_for()
            self.assertEqual(page.locator('tbody tr').count(),2)
            page.locator('#id_need').select_option('needed')
            page.wait_for_url('**need=needed**')
            self.assertEqual(page.locator('tbody tr').count(),1)
            page.get_by_role('button',name='Marcar todos desta página',exact=True).click()
            self.assertTrue(page.get_by_role('checkbox',name='Selecionar NEED-UI',exact=True).is_checked())
            page.get_by_role('button',name='Desmarcar todos',exact=True).click()
            self.assertFalse(page.get_by_role('checkbox',name='Selecionar NEED-UI',exact=True).is_checked())
            page.get_by_role('button',name='Marcar todos desta página',exact=True).click()
            self.assertEqual(page.locator('#planning-selection-count').inner_text(), '1 de 1 selecionados nesta página')
            for label, extension in [('Exportar Excel', '.xlsx'), ('Exportar PDF', '.pdf')]:
                with page.expect_download() as download:
                    page.get_by_role('button',name=label,exact=True).click()
                self.assertTrue(download.value.suggested_filename.endswith(extension))
                self.assertIsNone(download.value.failure())
            page.locator('#id_supplier').select_option('unknown')
            page.wait_for_url('**supplier=unknown**')
            page.locator('#id_grouping').select_option('supplier')
            page.wait_for_url('**grouping=supplier**')
            self.assertEqual(page.locator('.supplier-group').inner_text(), 'Sem histórico de fornecedor')
            page.reload()
            self.assertEqual(page.locator('#id_supplier').input_value(), 'unknown')
            self.assertEqual(page.locator('#id_grouping').input_value(), 'supplier')
            page.screenshot(path=str(output/'planning-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
            suggestion = page.locator('td[data-label="Sugestão"]').bounding_box()
            self.assertLessEqual(suggestion['x'] + suggestion['width'],390)
            page.screenshot(path=str(output/'planning-mobile.png'),full_page=True)
            page.set_viewport_size({'width':1440,'height':1050})
            page.goto(self.live_server_url+'/estoque/produtos/')
            page.get_by_role('link',name='Movimentar estoque',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.get_by_role('searchbox',name='Produto',exact=True).fill('TEST-01')
            modal.get_by_role('button',name='TEST-01 · Produto de demonstração',exact=True).click()
            modal.get_by_label('Local de origem').select_option(str(location.pk))
            modal.get_by_label('Quantidade:',exact=True).fill('2')
            modal.get_by_label('Custo unitário (R$):',exact=True).fill('10')
            modal.get_by_label('Motivo / documento:',exact=True).fill('Entrada sintética')
            page.screenshot(path=str(output/'operation-desktop.png'),full_page=True)
            modal.get_by_role('button',name='Confirmar',exact=True).click()
            page.get_by_text('Movimento confirmado.',exact=True).wait_for()
            menu=page.locator('.nav-submenu[data-menu="stock"]')
            if not menu.get_attribute('open') is not None:menu.locator('summary').click()
            page.get_by_role('link',name='Produtos e saldos',exact=True).click()
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'products-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            self.assertEqual(errors,[])
            browser.close()
        p.refresh_from_db()
        self.assertEqual(p.quantity,12)
        self.assertEqual(p.value,70)

    def test_mvet15_switch_depot_search_and_totals(self):
        from playwright.sync_api import sync_playwright
        company = Company.objects.update_or_create(pk=1, defaults={})[0]
        actor = User.objects.create_superuser('ui-depots')
        loja = StockLocation.objects.create(name='Estoque Mercadovet')
        full = StockLocation.objects.create(name='Full Mercado Livre')
        company.default_stock_location = loja; company.save()
        product = Product.objects.create(sku='31', name='Produto de teste por depósito')
        Product.objects.create(sku='1031', name='Outro produto')
        for location, qty, cost in [(loja, '10', '5'), (full, '4', '20')]:
            execute(actor=actor, key=uuid4(), kind='RECEIPT', date=company.cutover_date, reason='Teste sintético', product_id=product.pk, location_id=location.pk, quantity=Decimal(qty), cost=Decimal(cost))
        client = Client(); client.force_login(actor)
        output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(); context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+'/estoque/produtos/')
            totals=page.get_by_role('region',name='Valores de todo o estoque').inner_text()
            page.get_by_role('navigation',name='Selecionar depósito').get_by_role('link',name='Full Mercado Livre',exact=True).click()
            page.locator('.stock-locations a[aria-current="page"]').filter(has_text='Full Mercado Livre').wait_for()
            self.assertEqual(page.get_by_role('region',name='Valores de todo o estoque').inner_text(),totals)
            page.get_by_label('SKU ou nome').fill('31');page.get_by_role('button',name='Filtrar',exact=True).click()
            self.assertEqual(page.locator('tbody tr').count(),1)
            row=page.locator('tbody tr').inner_text()
            self.assertIn('4,0000',row);self.assertIn('20,000000',row);self.assertNotIn('1031',row)
            page.screenshot(path=str(output/'mvet15-full-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'mvet15-full-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            browser.close()

    def test_count_filter_currency_and_back_navigation(self):
        from playwright.sync_api import sync_playwright
        company=Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('count-ui')
        location=StockLocation.objects.create(name='Estoque Mercadovet')
        StockLocation.objects.create(name='Full Mercado Livre')
        company.default_stock_location=location;company.save()
        product=Product.objects.create(sku='31',name='Produto para contagem')
        Product.objects.create(sku='32',name='Produto zerado')
        execute(actor=actor,key=uuid4(),kind='RECEIPT',date=company.cutover_date,reason='Teste UI',product_id=product.pk,location_id=location.pk,quantity=Decimal('10'),cost=Decimal('500'))
        client=Client();client.force_login(actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.on('dialog',lambda dialog:dialog.accept())
            origin=self.live_server_url+'/estoque/produtos/?location='+str(location.pk)+'&positive=1'
            page.goto(origin)
            self.assertEqual(page.locator('tbody tr').count(),1)
            self.assertIn('R$ 5.000,00',page.get_by_role('region',name='Valores de todo o estoque').inner_text())
            page.get_by_role('link',name='Produto para contagem',exact=True).click()
            page.get_by_role('link',name='Editar cadastro',exact=True).click()
            page.get_by_role('button',name='Fechar janela de ação',exact=True).click()
            page.get_by_role('heading',name='Produto para contagem',exact=True).wait_for()
            page.get_by_role('link',name='← Voltar',exact=True).click()
            self.assertEqual(page.url,origin)
            page.get_by_role('link',name='Contar / ajustar',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.get_by_label('Quantidade contada:',exact=True).fill('7')
            modal.get_by_label('Motivo / observação da contagem:',exact=True).fill('Conferência visual de teste')
            modal.get_by_role('button',name='Confirmar contagem',exact=True).click()
            page.get_by_text('Contagem registrada. Ajuste aplicado ao depósito.',exact=True).wait_for()
            self.assertEqual(page.url,origin)
            self.assertIn('7,0000',page.locator('tbody tr').inner_text())
            output=Path('artifacts');output.mkdir(exist_ok=True)
            page.screenshot(path=str(output/'stock-count-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'stock-count-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.get_by_role('link',name='Produto para contagem',exact=True).click()
            page.get_by_role('button',name='Inativar produto',exact=True).click()
            page.get_by_text('Produto inativado; saldos e histórico preservados.',exact=True).wait_for()
            self.assertEqual(page.url,origin)
            browser.close()
        product.refresh_from_db();self.assertEqual(product.quantity,7);self.assertFalse(product.active)

    def test_retail_pricing_and_snapshot_preview(self):
        import json
        from django.utils import timezone
        from playwright.sync_api import sync_playwright
        company=Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('pricing-browser')
        location=StockLocation.objects.create(name='Estoque Mercadovet')
        company.default_stock_location=location;company.save()
        p=Product.objects.create(sku='PRICE-1',name='Produto sintético para preço')
        execute(actor=actor,key=uuid4(),kind='RECEIPT',date=timezone.localdate(),reason='Teste',product_id=p.pk,location_id=location.pk,quantity=Decimal(5),cost=Decimal(10))
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        raw=json.dumps(dict(version=2,date=str(timezone.localdate()),locations=[dict(location=location.name,complete=True,items=[dict(sku=p.sku,name=p.name,unit='UN',quantity='6',cost='12',value='72')])]))
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+'/estoque/produtos/')
            page.locator('td').filter(has_text='R$ 13,50').wait_for()
            page.get_by_role('link',name='Alterar markup de '+p.name).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.get_by_label('Markup individual (%):',exact=True).fill('40')
            modal.get_by_role('button',name='Confirmar',exact=True).click()
            page.locator('td').filter(has_text='R$ 14,00').wait_for()
            page.screenshot(path=str(output/'retail-pricing-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.screenshot(path=str(output/'retail-pricing-mobile.png'),full_page=True)
            page.set_viewport_size({'width':1440,'height':1000})
            page.get_by_text('Cadastros, preços e exportações',exact=True).click()
            page.get_by_role('link',name='Atualizar posição de estoque',exact=True).click()
            page.locator('input[type=file]').set_input_files({'name':'snapshot.json','mimeType':'application/json','buffer':raw.encode()})
            page.get_by_role('button',name='Conferir arquivo',exact=True).click()
            page.get_by_role('button',name='Aplicar conciliação no MVet').wait_for()
            page.screenshot(path=str(output/'inventory-reconciliation-preview.png'),full_page=True)
            page.get_by_role('button',name='Aplicar conciliação no MVet').click()
            page.get_by_text('Conciliação já aplicada. Reenviar o mesmo arquivo não duplica ajustes.',exact=True).wait_for()
            from .test_spreadsheet import workbook
            content=workbook([['SKU','Produto','Quantidade','Custo médio'],[p.sku,p.name,4,15],['EXCEL-NEW','Novo produto da planilha',2,3]])
            page.locator('input[type=file]').set_input_files({'name':'stock.xlsx','mimeType':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','buffer':content})
            page.locator('#id_location').select_option(str(location.pk))
            page.locator('#id_mode').select_option('current')
            page.get_by_role('button',name='Conferir arquivo',exact=True).click()
            page.get_by_role('button',name='Aplicar conciliação no MVet').wait_for()
            page.get_by_text('Conferir alterações por produto',exact=True).click()
            page.get_by_role('cell').filter(has_text='Novo produto da planilha').wait_for()
            page.screenshot(path=str(output/'inventory-excel-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.screenshot(path=str(output/'inventory-excel-mobile.png'),full_page=True)
            page.get_by_role('button',name='Aplicar conciliação no MVet').click()
            page.get_by_text('Conciliação já aplicada. Reenviar o mesmo arquivo não duplica ajustes.',exact=True).wait_for()
            browser.close()
        p.refresh_from_db();self.assertEqual((p.quantity,p.average_cost),(4,15))
        self.assertEqual(Product.objects.get(sku='EXCEL-NEW').quantity,2)

    def test_batch_transfer_multiple_products(self):
        from playwright.sync_api import sync_playwright
        from django.utils import timezone
        from .models import StockBalance, StockOperation
        Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('batch-ui-owner')
        origin=StockLocation.objects.create(name='Loja teste')
        target=StockLocation.objects.create(name='Full teste')
        for sku in ['BATCH-01','BATCH-02']:
            product=Product.objects.create(sku=sku,name='Produto '+sku)
            execute(actor=actor,key=uuid4(),kind='RECEIPT',date=timezone.localdate(),reason='Teste',
                product_id=product.pk,location_id=origin.pk,quantity=Decimal('10'),cost=Decimal('5'))
        client=Client();client.force_login(actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            context=browser.new_context(viewport={'width':1440,'height':1050})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page()
            page.goto(self.live_server_url+'/estoque/transferir-varios/')
            page.locator('#id_location').select_option(str(origin.pk))
            page.locator('#id_target_location').select_option(str(target.pk))
            page.locator('#id_reason').fill('Envio Full teste navegador')
            for index,sku in enumerate(['BATCH-01','BATCH-02']):
                page.locator(f'#id_form-{index}-product_search').fill(sku)
                page.get_by_role('button',name=sku+' · Produto '+sku,exact=True).click()
                page.locator(f'#id_form-{index}-quantity').fill(str(index+2))
            page.get_by_role('button',name='Adicionar produto',exact=True).click()
            self.assertEqual(page.locator('#component-rows fieldset').count(),3)
            page.locator('#id_form-2-DELETE').check()
            page.set_viewport_size({'width':390,'height':844})
            page.get_by_role('button',name='Confirmar transferência de todos',exact=True).click()
            page.wait_for_url('**/movimentos/*/')
            browser.close()
        self.assertEqual(StockOperation.objects.get(reason='Envio Full teste navegador').movements.count(),4)
        self.assertEqual(list(StockBalance.objects.filter(location=target).order_by('product__sku').values_list('quantity',flat=True)),[Decimal('2'),Decimal('3')])
