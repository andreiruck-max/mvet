"""Synthetic end-to-end purchase, receipt and warehouse transfer."""
import os
from pathlib import Path
from decimal import Decimal
from unittest import skipUnless
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings, Client
from django.contrib.auth.models import User
from apps.core.models import Company
from apps.products.models import Product
from apps.inventory.models import StockLocation
from .models import Purchase, Supplier

@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance is enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class PurchasesBrowser(StaticLiveServerTestCase):
    def test_group_stock_invoice_explains_ownership_and_keeps_draft_editable(self):
        from django.urls import reverse
        from django.utils import timezone
        from playwright.sync_api import expect, sync_playwright
        from .models import PurchaseItem

        Company.objects.get_or_create(pk=1)
        company, _ = Company.objects.update_or_create(pk=2, defaults={'active': False, 'cnpj': '22222222000122'})
        actor = User.objects.create_superuser('group-invoice-browser')
        product = Product.objects.create(sku='INT-BR', name='Produto sintético')
        purchase = Purchase.objects.create(
            supplier=Supplier.objects.create(legal_name='Fornecedor sintético', document=company.cnpj),
            location=StockLocation.objects.create(name='Depósito de teste'), date=timezone.localdate(),
            document='NF-INTERNA', created_by=actor,
        )
        PurchaseItem.objects.create(purchase=purchase, product=product, quantity=2, unit_cost=5,
                                    subtotal=10, allocated_total=10, name_snapshot=product.name)
        client = Client()
        client.force_login(actor)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            context.add_cookies([{'name':'sessionid', 'value':client.cookies['sessionid'].value, 'url':self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('purchase_detail', args=[purchase.pk]))
            expect(page.get_by_role('heading', name='Fornecimento entre empresas')).to_be_visible()
            expect(page.get_by_role('button', name='Confirmar compra', exact=True)).to_have_count(0)
            expect(page.get_by_role('button', name='Confirmar compra e recebimento')).to_have_count(0)
            page.get_by_role('link', name='Editar rascunho').click()
            expect(page.get_by_label('NF / documento:', exact=True)).to_have_value('NF-INTERNA')
            browser.close()

    def test_same_supplier_document_opens_only_the_current_buyers_purchase(self):
        from django.urls import reverse
        from django.utils import timezone
        from playwright.sync_api import sync_playwright
        Company.objects.get_or_create(pk=1)
        Company.objects.get_or_create(pk=2,defaults={'active':False})
        actor=User.objects.create_superuser('purchase-scope-browser')
        fields=dict(supplier=Supplier.objects.create(legal_name='Fornecedor compartilhado'),
                    location=StockLocation.objects.create(name='Depósito compartilhado'),
                    document='NF-DEMO-2',series='1',date=timezone.localdate(),created_by=actor)
        primary,secondary=[Purchase.objects.create(company_id=owner,**fields) for owner in (1,2)]
        client=Client();client.force_login(actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            context=browser.new_context()
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page()
            page.goto(self.live_server_url+reverse('purchases'))
            link=page.get_by_role('link',name='NF-DEMO-2 / 1',exact=True)
            link.wait_for()
            self.assertEqual(link.count(),1)
            self.assertEqual(link.get_attribute('href'),reverse('purchase_detail',args=[primary.pk]))
            resp=page.goto(self.live_server_url+reverse('purchase_detail',args=[secondary.pk]))
            self.assertEqual(resp.status,404)
            browser.close()

    def test_supplier_purchase_receipt_and_transfer(self):
        from playwright.sync_api import sync_playwright
        physical=StockLocation.objects.create(name='Estoque Mercadovet');full=StockLocation.objects.create(name='Estoque Full')
        Company.objects.update_or_create(pk=1, defaults={'default_stock_location': physical, 'purchase_credit_policy': 'Orientação contábil de teste'})[0]
        actor=User.objects.create_superuser('purchases-browser')
        first=Product.objects.create(sku='PUR-01',name='Primeiro produto de demonstração')
        second=Product.objects.create(sku='PUR-02',name='Segundo produto de demonstração')
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(self.live_server_url+'/compras/fornecedores/novo/')
            page.get_by_label('Razão social / nome:',exact=True).fill('Fornecedor de demonstração')
            page.get_by_role('button',name='Salvar fornecedor',exact=True).click()
            page.get_by_role('heading',name='Fornecedor de demonstração',exact=True).wait_for()
            page.goto(self.live_server_url+'/compras/nova/')
            page.get_by_label('Fornecedor:',exact=True).select_option(label='Fornecedor de demonstração')
            page.get_by_label('NF / documento:',exact=True).fill('DEMO-987')
            page.get_by_label('Desconto (R$):',exact=True).click()
            page.get_by_label('Desconto (R$):',exact=True).press_sequentially('100')
            page.get_by_label('Frete incluído na nota (R$):',exact=True).click()
            page.get_by_label('Frete incluído na nota (R$):',exact=True).press_sequentially('300')
            page.get_by_role('searchbox',name='Produto',exact=True).fill('PUR-01')
            page.get_by_role('button',name='PUR-01 · Primeiro produto de demonstração',exact=True).click()
            page.get_by_label('Quantidade:',exact=True).fill('2')
            price=page.get_by_label('Preço unitário (R$):',exact=True)
            price.fill('1000.123456');price.press('Tab')
            self.assertEqual(price.input_value(),'1.000,123456')
            page.locator('#purchase-total').get_by_text('Total previsto: R$ 2002,25',exact=False).wait_for()
            price.fill('10')
            panel=page.get_by_text('Impostos e créditos deste produto',exact=True).first
            panel.click()
            # Money inputs consume single keystrokes as cents (money.js).
            ipi=page.locator('#id_form-0-ipi')
            st=page.locator('#id_form-0-st')
            ipi.click();ipi.press_sequentially('200')
            st.click();st.press_sequentially('500')
            self.assertEqual(ipi.input_value(),'2,00')
            self.assertEqual(st.input_value(),'5,00')
            page.locator('#purchase-total').get_by_text('Total previsto: R$ 24,00',exact=False).wait_for()
            page.locator('#purchase-total').get_by_text('R$ 29,00',exact=False).wait_for()
            credit = page.locator('#id_form-0-recoverable_tax')
            credit.click()
            credit.press_sequentially('300')
            total = page.locator('#purchase-total')
            total.get_by_text('Crédito recuperável exige regra contábil', exact=False).wait_for()
            page.locator('#id_form-0-credit_evidence').fill('Apuração sintética B')
            total.get_by_text('Total previsto: R$ 24,00', exact=False).wait_for()
            total.get_by_text('Custo de aquisição com frete e impostos fora da nota: R$ 26,00', exact=False).wait_for()
            credit.click()
            credit.press_sequentially('0')
            ipi.click();ipi.press_sequentially('0')
            st.click();st.press_sequentially('0')
            self.assertEqual(ipi.input_value(),'0,00')
            self.assertEqual(st.input_value(),'0,00')
            panel.click()
            page.get_by_role('button',name='Adicionar produto',exact=True).click()
            page.get_by_role('searchbox',name='Produto',exact=True).nth(1).fill('PUR-02')
            page.get_by_role('button',name='PUR-02 · Segundo produto de demonstração',exact=True).click()
            page.get_by_label('Preço unitário (R$):',exact=True).nth(1).fill('20')
            page.get_by_text('Total previsto: R$ 42,00 · Parcelas: R$ 0,00 · Divergência: R$ 42,00 a menos nas parcelas.',exact=True).wait_for()
            page.get_by_role('button',name='Adicionar parcela',exact=True).click()
            page.get_by_label('Valor da parcela (R$):',exact=True).fill('21')
            page.get_by_role('button',name='Adicionar parcela',exact=True).click()
            self.assertEqual(page.get_by_label('Valor da parcela (R$):',exact=True).nth(1).input_value(),'21,00')
            page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(output/'purchase-entry-desktop.png'),full_page=True)
            page.get_by_role('button',name='Salvar e revisar compra',exact=True).click()
            page.get_by_text('Rascunho salvo. Confira o total, o rateio e as parcelas.',exact=True).wait_for()
            page.get_by_role('button',name='Confirmar compra',exact=True).click()
            page.get_by_text('Compra confirmada. Parcelas registradas; estoque aguarda recebimento.',exact=True).wait_for()
            page.get_by_role('button',name='Confirmar recebimento',exact=True).click()
            page.get_by_text('Compra recebida. Estoque e custo médio atualizados.',exact=True).wait_for()
            page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(output/'purchase-received-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(output/'purchase-received-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.get_by_role('link',name='Transferir produtos para outro estoque',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.get_by_label('Operação:',exact=True).select_option('TRANSFER')
            modal.get_by_role('searchbox',name='Produto',exact=True).fill('PUR-01')
            modal.get_by_role('button',name='PUR-01 · Primeiro produto de demonstração',exact=True).click()
            modal.get_by_label('Local de origem:',exact=True).select_option(str(physical.pk))
            modal.get_by_label('Local de destino:',exact=True).select_option(str(full.pk))
            modal.get_by_label('Quantidade:',exact=True).fill('1')
            modal.get_by_label('Motivo / documento:',exact=True).fill('Reposição do Full')
            modal.get_by_role('button',name='Confirmar',exact=True).click()
            page.get_by_text('Movimento confirmado.',exact=True).wait_for()
            page.set_viewport_size({'width':1440,'height':1050})
            page.goto(self.live_server_url+'/compras/')
            self.assertLess(page.get_by_role('link',name='DEMO-987',exact=True).bounding_box()['y'],800)
            page.screenshot(path=str(output/'purchases-compact-desktop.png'),full_page=True)
            self.assertEqual(errors,[]);browser.close()
        purchase=Purchase.objects.get(document='DEMO-987');self.assertEqual(purchase.status,'RECEIVED');self.assertEqual(purchase.total,42);self.assertEqual(purchase.installments.count(),2)
        first.refresh_from_db();self.assertEqual(first.quantity,2);self.assertEqual(first.value,21);self.assertEqual(first.average_cost,Decimal('10.5'))
        self.assertEqual(first.balances.get(location=physical).quantity,1);self.assertEqual(first.balances.get(location=full).quantity,1)


from .tests import Fixture


@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance is enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class DirectReceiptBrowser(Fixture, StaticLiveServerTestCase):
    def test_invalid_date_then_confirm_in_popup_with_list_filter_preserved(self):
        from datetime import timedelta
        from django.urls import reverse
        from playwright.sync_api import sync_playwright
        from apps.finance.models import FinancialTitle
        purchase=self.draft()
        client=Client();client.force_login(self.admin)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context()
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page()
            page.goto(self.live_server_url+reverse('purchases')+'?q=100')
            page.get_by_role('link',name='100',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            field=modal.get_by_label('Data do recebimento:',exact=True)
            field.fill((self.date-timedelta(days=1)).isoformat())
            modal.get_by_role('button',name='Confirmar compra e recebimento',exact=True).click()
            modal.get_by_text('Recebimento não pode ser anterior à compra.',exact=True).wait_for()
            self.assertTrue(modal.get_by_role('button',name='Confirmar compra e recebimento',exact=True).is_visible())
            field.fill(self.date.isoformat())
            modal.get_by_role('button',name='Confirmar compra e recebimento',exact=True).click()
            page.get_by_text('Compra confirmada e recebida. Pagamento permanece separado.',exact=True).wait_for()
            self.assertIn('q=100',page.url)
            browser.close()
        purchase.refresh_from_db()
        self.assertEqual(purchase.status,'RECEIVED')
        self.assertEqual(FinancialTitle.objects.count(),1)
