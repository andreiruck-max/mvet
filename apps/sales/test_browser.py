"""End-to-end sale entry using only synthetic inventory."""
import os
from pathlib import Path
from decimal import Decimal
from unittest import skipUnless
from uuid import uuid4
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings, Client
from django.contrib.auth.models import User
from apps.core.models import Company
from apps.products.models import Product
from apps.inventory.models import StockLocation
from apps.inventory.services import execute
from .models import SalesChannel, TaxRule, Sale
from .tests import Fixture
from .test_supply_invoices import SupplyInvoiceFixture

@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance is enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class RecoveryBrowser(Fixture,StaticLiveServerTestCase):
    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_identify_partial_supply_and_reverse_from_sale(self):
        from django.urls import reverse
        from playwright.sync_api import expect, sync_playwright
        from .models import SaleSupplyAllocation

        sale = self.confirmed(items=[(self.product.pk, Decimal(14))])
        agro = Company.objects.get_or_create(pk=2, defaults={'name': 'Agro sintética', 'active': False})[0]
        client = Client()
        client.force_login(self.actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(locale='pt-BR')
            context.add_cookies([{'name': 'sessionid', 'value': client.cookies['sessionid'].value,
                                 'url': self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('sale_detail', args=[sale.pk]))
            page.get_by_role('link', name='Origem do fornecimento').click()
            page.get_by_label('Empresa fornecedora').select_option(str(agro.pk))
            page.get_by_label('Quantidade da fornecedora').fill('1.5')
            page.get_by_label('Documento ou referência de origem').fill('Origem sintética 7')
            page.get_by_role('button', name='Registrar origem').click()
            cells = page.get_by_role('table').get_by_role('row').nth(1).get_by_role('cell')
            expect(cells.nth(3)).to_have_text('4')
            expect(cells.nth(4)).to_have_text('1,5000')
            expect(cells.nth(5)).to_have_text('2,5000')
            page.get_by_text('Estornar origem', exact=True).click()
            page.get_by_label('Motivo do estorno').fill('Referência substituída')
            page.get_by_role('button', name='Confirmar estorno de origem').click()
            expect(cells.nth(4)).to_have_text('0')
            expect(cells.nth(5)).to_have_text('4')
            expect(page.get_by_text('Referência substituída', exact=False)).to_be_visible()
            browser.close()
        self.assertEqual(list(SaleSupplyAllocation.objects.order_by('pk').values_list('quantity', flat=True)),
                         [Decimal('1.5'), Decimal('-1.5')])

    def test_shortfall_stays_visible_after_new_stock_arrives(self):
        from django.urls import reverse
        from playwright.sync_api import expect, sync_playwright

        sale = self.confirmed(items=[(self.product.pk, Decimal('12.5'))])
        item = sale.items.get()
        self.receive(self.product, Decimal(30), Decimal(7))
        client = Client()
        client.force_login(self.actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(locale='pt-BR')
            context.add_cookies([{'name': 'sessionid', 'value': client.cookies['sessionid'].value,
                                 'url': self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('sale_detail', args=[sale.pk]))
            section = page.get_by_role('region', name='Saída sem saldo próprio')
            cells = section.get_by_role('row').nth(1).get_by_role('cell')
            expect(cells).to_have_text([f'{self.product.sku} · Item #{item.pk}', self.product.sku,
                                        self.location.name, '12,5000', '2,5000'])
            browser.close()

    def test_correct_confirmed_sale_with_cent_typing(self):
        from playwright.sync_api import sync_playwright
        from apps.inventory.models import StockMovement
        from django.urls import reverse
        sale=self.confirmed(fees=Decimal('41.62'));moves=StockMovement.objects.count()
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+reverse('sale_detail',args=[sale.pk]))
            page.get_by_role('link',name='Corrigir venda').click()
            fees=page.get_by_label('Taxas (R$):',exact=True);fees.click();fees.press_sequentially('2081')
            self.assertEqual(fees.input_value(),'20,81')
            shipping=page.get_by_label('Frete pago (R$):',exact=True);shipping.click();shipping.press_sequentially('23500')
            self.assertEqual(shipping.input_value(),'235,00')
            shipping.press('Backspace');self.assertEqual(shipping.input_value(),'23,50')
            page.locator('#id_tax_mode').select_option('amount')
            page.locator('#id_corrected_tax_amount').fill('12.34')
            page.get_by_label('Motivo da correção:',exact=True).fill('Corrigir taxa, frete e imposto')
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/sale-correction-desktop.png',full_page=True)
            page.get_by_role('button',name='Salvar correção').click()
            page.get_by_text('Venda corrigida. Canal, estoque e relatórios atualizados; histórico preservado.',exact=True).wait_for()
            page.get_by_role('link',name='Corrigir venda',exact=True).click()
            self.assertEqual(page.locator('#id_corrected_tax_amount').input_value(),'12,34')
            page.locator('#id_tax_mode').select_option('rate')
            page.locator('#id_tax_rate').fill('8.1250')
            page.get_by_label('Motivo da correção:',exact=True).fill('Aplicar alíquota exclusiva')
            page.get_by_role('button',name='Salvar correção').click()
            page.get_by_text('Venda corrigida. Canal, estoque e relatórios atualizados; histórico preservado.',exact=True).wait_for()
            browser.close()
        sale.refresh_from_db();self.assertEqual(sale.fees,Decimal('20.81'));self.assertEqual(sale.shipping_paid,Decimal('23.50'))
        self.assertEqual(sale.tax_snapshot['rate'],'8.1250')
        self.assertEqual(sale.tax_amount,(Decimal(sale.tax_snapshot['base_amount'])*Decimal('.08125')).quantize(Decimal('.01')))
        self.assertEqual(StockMovement.objects.count(),moves)

    def test_correct_channel_and_stock_from_sale(self):
        from playwright.sync_api import sync_playwright
        from django.urls import reverse
        from django.utils import timezone
        from apps.inventory.models import StockBalance
        sale=self.confirmed()
        location=StockLocation.objects.create(name='Full correção')
        channel=SalesChannel.objects.create(name='Canal corrigido')
        execute(actor=self.actor,key=uuid4(),kind='RECEIPT',date=timezone.localdate(),reason='Destino',product_id=self.product.pk,location_id=location.pk,quantity=Decimal(10),cost=Decimal(8))
        client=Client();client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+reverse('sale_correct',args=[sale.pk]))
            page.get_by_label('Canal:',exact=True).select_option(str(channel.pk))
            page.get_by_label('Estoque da venda:',exact=True).select_option(str(location.pk))
            page.get_by_label('Motivo da correção:',exact=True).fill('Venda lançada no depósito incorreto')
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/sale-context-correction.png',full_page=True)
            page.get_by_role('button',name='Salvar correção').click()
            page.get_by_text('Venda corrigida. Canal, estoque e relatórios atualizados; histórico preservado.',exact=True).wait_for()
            browser.close()
        sale.refresh_from_db()
        self.assertEqual((sale.channel_id,sale.location_id),(channel.pk,location.pk))
        self.assertEqual(StockBalance.objects.get(product=self.product,location=location).quantity,8)

    def test_recover_cancelled_sale_from_details(self):
        from playwright.sync_api import sync_playwright, expect
        from .services import confirm, cancel
        from .models import SaleRecovery
        sale=self.draft(fees=Decimal('41.62'))
        sale=confirm(actor=self.actor,sale_id=sale.pk,revision=sale.revision)
        sale=cancel(actor=self.actor,sale_id=sale.pk,reason='Taxa incorreta')
        client=Client();client.force_login(self.actor)
        output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            page.goto(self.live_server_url+f'/vendas/{sale.pk}/')
            page.get_by_role('link',name='Recuperar venda / corrigir taxa',exact=True).click()
            page.get_by_label('Taxas corrigidas (R$):',exact=True).fill('20.81')
            page.get_by_label('Motivo da recuperação:',exact=True).fill('Cancelamento por engano ao corrigir taxa')
            page.screenshot(path=str(output/'sale-recovery-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'sale-recovery-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.get_by_role('button',name='Recuperar venda e corrigir taxa',exact=True).click()
            page.get_by_text('Venda recuperada com taxa corrigida. Estoque e relatórios atualizados; histórico preservado.',exact=True).wait_for()
            expect(page.get_by_role('heading',name='Histórico de recuperações')).to_be_visible()
            self.assertEqual(errors,[]);browser.close()
        sale.refresh_from_db();self.product.refresh_from_db()
        self.assertEqual(sale.status,'CONFIRMED');self.assertEqual(sale.fees,Decimal('20.81'))
        self.assertEqual(sale.cmv,Decimal('10'));self.assertEqual(self.product.quantity,Decimal('8'))
        self.assertEqual(SaleRecovery.objects.count(),1)

@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance is enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class SalesBrowser(StaticLiveServerTestCase):
    def test_create_confirm_cancel_multiline_sale(self):
        from playwright.sync_api import sync_playwright
        company=Company.objects.update_or_create(pk=1, defaults={})[0];actor=User.objects.create_superuser('sales-browser')
        location=StockLocation.objects.create(name='Local de teste');channel=SalesChannel.objects.create(name='Canal de teste')
        full=StockLocation.objects.create(name='Estoque Full')
        company.default_stock_location=location;company.save(update_fields=['default_stock_location'])
        rule=TaxRule.objects.create(name='Regra de demonstração',rate=Decimal('5'),starts_on=company.cutover_date,base='REVENUE')
        product=Product.objects.create(sku='DEMO-01',name='Produto de demonstração')
        execute(actor=actor,key=uuid4(),kind='OPENING',date=company.cutover_date,reason='Dados sintéticos',product_id=product.pk,location_id=location.pk,quantity=Decimal('10'),cost=Decimal('5'))
        execute(actor=actor,key=uuid4(),kind='TRANSFER',date=company.cutover_date,reason='Transferência sintética',product_id=product.pk,location_id=location.pk,target_location_id=full.pk,quantity=Decimal('4'))
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(self.live_server_url+'/vendas/nova/')
            self.assertEqual(page.get_by_label('Estoque da venda:',exact=True).input_value(),str(location.pk))
            page.get_by_label('Estoque da venda:',exact=True).select_option(str(full.pk))
            page.get_by_label('Número da NF:',exact=True).fill('9876')
            page.get_by_label('Valor dos produtos (R$):',exact=True).fill('100')
            page.get_by_role('searchbox',name='Produto',exact=True).fill('DEMO-01')
            page.get_by_role('button',name='DEMO-01 · Produto de demonstração',exact=True).click()
            page.get_by_label('Quantidade:',exact=True).fill('2')
            page.get_by_role('button',name='Adicionar produto',exact=True).click()
            page.get_by_role('searchbox',name='Produto',exact=True).nth(1).fill('DEMO-01')
            page.get_by_role('button',name='DEMO-01 · Produto de demonstração',exact=True).click()
            page.get_by_label('Quantidade:',exact=True).nth(1).fill('1')
            page.get_by_text('Desconto, fretes, taxas e outras informações',exact=True).click()
            page.get_by_label('Desconto (R$):',exact=True).click()
            page.get_by_label('Desconto (R$):',exact=True).press_sequentially('500')
            page.get_by_text('Desconto, fretes, taxas e outras informações',exact=True).click()
            page.get_by_role('button',name='Adicionar taxa extra',exact=True).click()
            page.get_by_label('Taxa / descrição:',exact=True).fill('MDR')
            page.get_by_label('Valor (R$):',exact=True).fill('3.50')
            page.evaluate('window.scrollTo(0,0)')
            page.screenshot(path=str(output/'sales-entry-desktop.png'),full_page=True)
            page.get_by_role('button',name='Salvar e revisar',exact=True).click()
            page.get_by_text('Rascunho salvo. Revise e confirme para baixar o estoque.',exact=True).wait_for()
            page.get_by_role('button',name='Confirmar venda',exact=True).click()
            page.get_by_text('Venda confirmada. Estoque atualizado.',exact=True).wait_for()
            page.get_by_role('heading',name='Margem de contribuição',exact=True).wait_for()
            detail_url=page.url
            page.goto(self.live_server_url+f'/vendas/impostos/{rule.pk}/aliquota/')
            page.get_by_label('Nova alíquota (%):',exact=True).fill('10')
            page.get_by_label('Motivo da alteração:',exact=True).fill('Ajuste de teste')
            page.get_by_role('button',name='Aplicar alíquota e vigência',exact=True).click()
            page.get_by_text('Alíquota registrada. 1 venda(s) recalculada(s).',exact=True).wait_for()
            page.screenshot(path=str(output/'sales-tax-change.png'),full_page=True)
            page.goto(detail_url)
            page.screenshot(path=str(output/'sales-confirmed-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'sales-confirmed-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.locator('main summary').click();page.get_by_label('Motivo do cancelamento:',exact=True).fill('Cancelamento de teste')
            page.get_by_role('button',name='Confirmar cancelamento',exact=True).click()
            page.get_by_text('Venda cancelada. Movimentos preservados e estoque reposto, quando aplicável.',exact=True).wait_for()
            self.assertEqual(errors,[]);browser.close()
        product.refresh_from_db();self.assertEqual(product.quantity,10)
        sale=Sale.objects.get(invoice_number='9876');self.assertEqual(sale.status,'CANCELLED');self.assertEqual(sale.cmv,15);self.assertEqual(sale.extra_costs_total,Decimal('3.50'));self.assertEqual(sale.tax_amount,Decimal('9.50'))
        self.assertEqual(product.balances.get(location=full).quantity,4);self.assertEqual(product.balances.get(location=location).quantity,6)



@skipUnless(os.environ.get('MVET_BROWSER_TESTS') == '1', 'Browser acceptance is enabled in CI')
@override_settings(COMPANY_CONTEXT_ENABLED=True, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class SupplyInvoiceBrowser(SupplyInvoiceFixture, StaticLiveServerTestCase):
    def test_review_invoice_from_sale_identifies_the_month_and_signed_cost_difference(self):
        from django.urls import reverse
        from playwright.sync_api import expect, sync_playwright
        self.make_origin()
        self.make_invoice()
        client = Client()
        client.force_login(self.actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(locale='pt-BR')
            context.add_cookies([{'name':'sessionid', 'value':client.cookies['sessionid'].value, 'url':self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('sale_supply', args=[self.sale.pk]))
            page.get_by_role('link', name='Conferir NF de fornecimento').click()
            page.get_by_label('Chave da NF-e').fill(self.invoice.access_key)
            page.get_by_role('button', name='Calcular prévia do CMV').click()
            result = page.locator('section').filter(has=page.get_by_role('heading', name='Prévia do CMV da quantidade conferida'))
            for label in ('11/2026', '02/12/2026', 'R$ 50,00', 'R$ 56,00', 'R$ 6,00'):
                expect(result.get_by_text(label, exact=True)).to_be_visible()
            result.get_by_role('button', name='Vincular quantidade à NF').click()
            expect(page.get_by_text('Regularização disponível após ativação da fornecedora.', exact=True)).to_be_visible()
            page.get_by_text('Estornar vínculo documental', exact=True).click()
            page.locator('form').filter(has=page.get_by_role('button', name='Confirmar estorno documental')).get_by_label('Motivo').fill('Rever vínculo')
            page.get_by_role('button', name='Confirmar estorno documental').click()
            expect(page.get_by_text('Vínculo documental estornado.', exact=True)).to_be_visible()
            browser.close()
