import os
from pathlib import Path
from decimal import Decimal
from unittest import skipUnless
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from django.contrib.auth.models import User
from django.utils import timezone
from apps.core.models import Company
from .models import FinancialAccount as Account, FinancialTitle as Title, FinancialEntry as Entry
from .services import save_account


@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance is enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class FinanceBrowser(StaticLiveServerTestCase):
    def test_bank_statement_default_window_and_sticky_header(self):
        from playwright.sync_api import sync_playwright, expect
        today=timezone.localdate();Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('bank-flow-browser')
        account=save_account(actor=actor,data=dict(name='Banco sintético',kind='BANK',opening_date=today,opening_balance=Decimal('1000')))
        Title.objects.create(direction='PAY',description='Compra sintética · parcela 1',counterparty='Fornecedor demonstrativo',date=today,due_date=today,amount=Decimal('25'),actor=actor)
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            from django.urls import reverse
            page=context.new_page();page.goto(self.live_server_url+reverse('dashboard'))
            page.locator('[data-card="cash"] a').click()
            expect(page).to_have_url(self.live_server_url+'/financeiro/')
            expect(page.locator('#id_period')).to_have_value('next15')
            expect(page.locator('#id_mode')).to_have_value('actual')
            self.assertTrue(page.locator('.cash-payments-table').get_by_text('Fornecedor / favorecido: Fornecedor demonstrativo',exact=True).is_visible())
            self.assertEqual(page.locator('.cash-date').count(),16)
            self.assertEqual(page.locator('.cash-page nav[aria-label="Paginação"]').count(),0)
            self.assertEqual(page.locator('.cash-date.cash-today').count(),1)
            page.screenshot(path=str(output/'cash-today-default.png'),full_page=True)
            page.locator('.cash-matrix-wrap').evaluate('(el)=>el.scrollLeft=260')
            self.assertEqual(page.locator('.cash-matrix thead tr:nth-child(2) th').first.evaluate('(el)=>getComputedStyle(el).position'),'static')
            self.assertTrue(page.locator('.cash-matrix thead .cash-account').evaluate('(el)=>{const r=el.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2).closest(".cash-account")===el}'))
            page.screenshot(path=str(output/'cash-header-scrolled.png'),full_page=True)
            page.locator('#theme-toggle').click()
            page.screenshot(path=str(output/'cash-header-scrolled-dark.png'),full_page=True)
            page.locator('.cash-matrix tbody .cash-account a').first.click()
            modal=page.frame_locator('#action-modal-frame')
            expect(modal.get_by_role('heading',name='Banco sintético',exact=True)).to_be_visible()
            expect(page).to_have_url(self.live_server_url+'/financeiro/')
            modal.get_by_role('button',name='Consultar',exact=True).click()
            expect(modal.get_by_role('heading',name='Banco sintético',exact=True)).to_be_visible()
            expect(modal.locator('.sidebar')).to_have_count(0)
            page.get_by_role('button',name='Fechar janela de ação').click()
            page.locator('.cash-matrix tbody .cash-balance a').first.click()
            expect(modal.get_by_role('heading',name='Banco sintético · '+today.strftime('%d/%m/%Y'),exact=True)).to_be_visible()
            expect(page).to_have_url(self.live_server_url+'/financeiro/')
            self.assertEqual(len(context.pages),1)
            page.get_by_role('button',name='Fechar janela de ação').click()
            page.locator('.cash-matrix tbody .cash-account a').first.click()
            expect(modal.get_by_role('heading',name='Banco sintético',exact=True)).to_be_visible()
            expect(modal.get_by_role('link',name='Novo crédito',exact=True)).to_be_visible()
            modal.get_by_role('link',name='Novo crédito',exact=True).click()
            modal.get_by_label('Descrição:',exact=True).fill('Crédito no popup')
            modal.get_by_label('Valor (R$):',exact=True).fill('5,00')
            modal.get_by_label('Classificação:',exact=True).select_option('PRINCIPAL')
            modal.get_by_role('button',name='Registrar lançamento',exact=True).click()
            expect(modal.get_by_role('heading',name='Banco sintético',exact=True)).to_be_visible()
            expect(modal.get_by_text('Crédito no popup',exact=True)).to_be_visible()
            page.get_by_role('link',name='Abrir nesta página',exact=True).click()
            page.get_by_role('heading',name='Banco sintético',exact=True).wait_for()
            page.get_by_role('link',name='Novo débito',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            self.assertEqual(modal.get_by_label('Movimento:',exact=True).input_value(),'PAY')
            modal.get_by_label('Descrição:',exact=True).fill('Saída sintética')
            modal.get_by_label('Valor (R$):',exact=True).fill('15,00')
            modal.get_by_label('Classificação:',exact=True).select_option('PRINCIPAL')
            modal.get_by_role('button',name='Registrar lançamento',exact=True).click()
            page.get_by_text('Lançamento registrado na conta.',exact=True).wait_for()
            page.get_by_role('cell',name='990,00',exact=True).wait_for()
            page.screenshot(path=str(output/'bank-statement-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            self.assertFalse(page.evaluate('document.documentElement.scrollWidth>innerWidth'))
            page.screenshot(path=str(output/'bank-statement-mobile.png'),full_page=True)
            page.get_by_role('link',name='Editar / inativar',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.get_by_label('Ativa:',exact=True).uncheck()
            modal.get_by_role('button',name='Salvar conta',exact=True).click()
            page.get_by_role('link',name='Saldos e fluxo de caixa',exact=True).click()
            self.assertEqual(page.locator('.cash-matrix tbody .cash-account').count(),0)
            browser.close()
        account.refresh_from_db();self.assertFalse(account.active)
        self.assertEqual(sum(Entry.objects.values_list('amount',flat=True)),Decimal('-10'))

    def test_title_partial_payment_transfer_and_daily_cash(self):
        from playwright.sync_api import sync_playwright
        today=timezone.localdate();Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('finance-browser')
        save_account(actor=actor,data=dict(name='Conta A',kind='BANK',opening_date=today,opening_balance=Decimal('1000')))
        save_account(actor=actor,data=dict(name='Conta B',kind='BANK',opening_date=today,opening_balance=Decimal('0')))
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            page.goto(self.live_server_url+'/financeiro/titulos/novo/')
            page.get_by_label('Tipo:',exact=True).select_option('PAY')
            page.get_by_label('Descrição:',exact=True).fill('Pagamento de demonstração')
            page.get_by_label('Valor principal (R$):',exact=True).fill('100')
            page.get_by_label('Conta prevista:',exact=True).select_option(label='Conta A')
            classification = page.get_by_label('Classificação gerencial:',exact=True)
            self.assertEqual(classification.input_value(), '')
            classification.select_option('SALES_FREIGHT')
            self.assertIn('já informado na venda', page.locator('#id_category_helptext').inner_text())
            page.get_by_role('button',name='Registrar título',exact=True).click()
            page.get_by_role('heading',name='Pagar / antecipar parcela',exact=True).wait_for()
            page.get_by_label('Principal a baixar (R$):',exact=True).fill('40')
            page.get_by_label('Valor efetivamente pago / recebido (R$):',exact=True).fill('40')
            page.get_by_role('button',name='Confirmar liquidação',exact=True).click()
            page.get_by_text('Operação financeira confirmada.',exact=True).wait_for()
            page.screenshot(path=str(output/'finance-partial-desktop.png'),full_page=True)
            page.get_by_role('link',name='Transferir entre contas',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.get_by_label('Conta de origem:',exact=True).select_option(label='Conta A')
            modal.get_by_label('Conta de destino:',exact=True).select_option(label='Conta B')
            modal.get_by_label('Valor (R$):',exact=True).fill('200')
            modal.get_by_role('button',name='Confirmar transferência',exact=True).click()
            page.locator('#action-modal').wait_for(state='hidden')
            page.get_by_role('link',name='Fluxo diário',exact=True).click()
            page.get_by_label('Até:',exact=True).fill(today.isoformat())
            page.get_by_role('button',name='Consultar',exact=True).click()
            page.screenshot(path=str(output/'finance-cash-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(output/'finance-cash-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            self.assertEqual(errors,[]);browser.close()
        title=Title.objects.get();self.assertEqual(title.settled,40);self.assertEqual(title.remaining,60)
        self.assertEqual(Entry.objects.count(),3)

    def test_edit_title_from_list_and_audit(self):
        from playwright.sync_api import sync_playwright
        from django.urls import reverse
        from uuid import uuid4
        from .services import create_title
        Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('title-edit-browser')
        today=timezone.localdate()
        title=create_title(actor=actor,key=uuid4(),data=dict(direction='PAY',description='Título para editar',date=today,due_date=today,amount=Decimal('100'),category='OTHER'))
        client=Client();client.force_login(actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();page.goto(self.live_server_url+reverse('financial_titles'))
            page.get_by_role('link',name='Editar',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.locator('#id_description').fill('Título corrigido')
            modal.locator('#id_amount').fill('150.00')
            modal.locator('#id_counterparty').fill('Fornecedor corrigido')
            modal.locator('#id_category').select_option('FINANCIAL')
            modal.locator('#id_reason').fill('Conferência do lançamento')
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/title-edit.png',full_page=True)
            modal.get_by_role('button',name='Salvar alterações',exact=True).click()
            page.get_by_role('link',name='Título corrigido',exact=True).click()
            page.get_by_role('heading',name='Título corrigido',exact=True).wait_for()
            self.assertIn('Conferência do lançamento',page.locator('main').inner_text())
            page.set_viewport_size({'width':390,'height':844})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.screenshot(path='artifacts/title-edited-mobile.png',full_page=True)
            browser.close()
        title.refresh_from_db();self.assertEqual(title.amount,Decimal('150'))
        self.assertEqual(title.edits.count(),1)

    def test_modal_cancel_validation_filters_focus_and_fallback(self):
        from playwright.sync_api import sync_playwright,expect
        from django.urls import reverse
        today=timezone.localdate();Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('modal-browser')
        first=save_account(actor=actor,data=dict(name='Origem modal',kind='BANK',opening_date=today,opening_balance=Decimal('1000')))
        second=save_account(actor=actor,data=dict(name='Destino modal',kind='BANK',opening_date=today,opening_balance=Decimal('0')))
        client=Client();client.force_login(actor)
        origin=self.live_server_url+reverse('financial_accounts')+'?q=teste'
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            page.goto(origin)
            trigger=page.get_by_role('link',name='Transferir entre contas',exact=True)
            trigger.click();modal=page.frame_locator('#action-modal-frame')
            expect(modal.get_by_role('heading',name='Transferência entre contas')).to_be_visible()
            expect(page).to_have_url(origin)
            self.assertEqual(len(context.pages),1)
            expect(modal.locator('.sidebar')).to_have_count(0)
            # Unrelated window messages cannot submit or close an action.
            page.evaluate("window.postMessage({mvetAction:'complete'},location.origin)")
            expect(page.locator('#action-modal')).to_be_visible()
            page.get_by_role('button',name='Fechar janela de ação').click()
            expect(trigger).to_be_focused()
            trigger.click()
            modal.get_by_label('Valor (R$):',exact=True).fill('10')
            page.once('dialog',lambda d:d.dismiss())
            page.get_by_role('button',name='Fechar janela de ação').click()
            expect(modal.get_by_label('Valor (R$):',exact=True)).to_have_value('10,00')
            page.once('dialog',lambda d:d.accept())
            page.get_by_role('button',name='Fechar janela de ação').click()
            trigger.click()
            modal.get_by_label('Conta de origem:',exact=True).select_option(str(first.pk))
            modal.get_by_label('Conta de destino:',exact=True).select_option(str(first.pk))
            modal.get_by_label('Valor (R$):',exact=True).fill('10')
            modal.get_by_role('button',name='Confirmar transferência').click()
            expect(modal.locator('.errorlist').first).to_be_visible()
            expect(page).to_have_url(origin)
            modal.get_by_label('Conta de destino:',exact=True).select_option(str(second.pk))
            page.set_viewport_size({'width':390,'height':844})
            self.assertLessEqual(modal.locator('body').evaluate('(el)=>el.scrollWidth'),390)
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/action-modal-mobile.png',full_page=True)
            page.set_viewport_size({'width':1440,'height':1000})
            page.screenshot(path='artifacts/action-modal-desktop.png',full_page=True)
            modal.get_by_role('button',name='Confirmar transferência').click()
            expect(page.locator('#action-modal')).to_be_hidden()
            expect(page).to_have_url(origin)
            expect(trigger).to_be_focused()
            trigger.click()
            expect(modal.get_by_role('heading',name='Transferência entre contas')).to_be_visible()
            page.get_by_role('link',name='Abrir nesta página',exact=True).click()
            expect(page).to_have_url(self.live_server_url+reverse('financial_transfer'))
            expect(page.get_by_role('heading',name='Transferência entre contas')).to_be_visible()
            # Preserve an unsaved origin form, including changes made by page helpers.
            page.goto(self.live_server_url+reverse('financial_title_new'))
            page.locator('#id_description').evaluate("el => { el.value = 'Rascunho preservado'; }")
            page.get_by_role('link',name='Transferir entre contas',exact=True).click()
            modal.get_by_label('Conta de origem:',exact=True).select_option(str(first.pk))
            modal.get_by_label('Conta de destino:',exact=True).select_option(str(second.pk))
            modal.get_by_label('Valor (R$):',exact=True).fill('5')
            modal.get_by_role('button',name='Confirmar transferência').click()
            expect(page.locator('#action-modal')).to_be_hidden()
            expect(page.locator('#id_description')).to_have_value('Rascunho preservado')
            expect(page.get_by_text('Ação processada. Seus campos em edição foram preservados.',exact=False)).to_be_visible()
            self.assertEqual(errors,[])
            nojs=browser.new_context(java_script_enabled=False)
            nojs.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            plain=nojs.new_page();plain.goto(origin)
            plain.get_by_role('link',name='Transferir entre contas',exact=True).click()
            expect(plain).to_have_url(self.live_server_url+reverse('financial_transfer'))
            browser.close()

        self.assertEqual(Entry.objects.count(),4)
        self.assertFalse(Title.objects.exists())

    def test_saved_bling_statement_and_bulk_refresh_without_duplicate_reads(self):
        from playwright.sync_api import sync_playwright, expect
        from unittest.mock import patch
        from concurrent.futures import ThreadPoolExecutor
        from django.db import connections
        def database(fn):
            def call():
                try: return fn()
                finally: connections.close_all()
            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(call).result()
        from apps.integrations.models import BlingConnection, BlingBankAccount, BlingBankRun, BlingBankEntry, BlingBankDay
        from apps.integrations import bank_services
        today=timezone.localdate();Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('statement-browser')
        account=save_account(actor=actor,data=dict(name='Carteira demonstrativa',kind='WALLET',opening_date=today,opening_balance=Decimal('100')))
        conn=BlingConnection.objects.create(pk=1,issuer='12345678000195',tokens='synthetic')
        external=BlingBankAccount.objects.create(connection=conn,external_id='12',description='Carteira Bling demonstrativa')
        link=bank_services.configure(actor=actor,account_id=account.pk,external=external,start_date=today,opening_balance=Decimal('100'),automatic=True)
        BlingBankEntry.objects.create(link=link,external_id='1',date=today,amount=Decimal('1200'),description='Liberação sintética salva',checked_at=timezone.now())
        BlingBankDay.objects.create(link=link,date=today,checked_at=timezone.now())
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            with page.expect_response(lambda response: '/bancos/' in response.url and '/atualizar/' in response.url):
                page.goto(self.live_server_url+f'/financeiro/contas/{account.pk}/')
            self.assertEqual(database(lambda: BlingBankRun.objects.count()),1)
            with page.expect_response(lambda response: '/atualizar/' in response.url):
                page.get_by_role('link',name='Ver extrato e diferenças',exact=True).click()
            expect(page.frame_locator('#action-modal-frame').get_by_role('heading',name='Carteira demonstrativa · conferência com Bling')).to_be_visible()
            # Expanding the modal opens a new document. Wait for that document's
            # refresh to reuse the pending run before simulating its completion.
            with page.expect_response(lambda response: response.request.method == 'POST'
                                      and '/atualizar/' in response.url and response.frame == page.main_frame):
                page.get_by_role('link',name='Abrir nesta página',exact=True).click()
            expect(page.get_by_text('Liberação sintética salva',exact=True)).to_be_visible()
            expect(page.locator('.workspace-location')).to_have_text('Financeiro / Bancos e contas')
            self.assertEqual(database(lambda: BlingBankRun.objects.count()),1)
            row=dict(id='1',contaFinanceira={'id':12},data=str(today),debCred='C',situacao='R',valor='1200',descricao='Liberação sintética salva')
            fee=dict(row,id='2',debCred='D',valor='200',descricao='Taxa sintética importada')
            def import_pages():
                run=BlingBankRun.objects.get()
                with patch('apps.integrations.bling.read',side_effect=[{'data':[row,fee]},{'data':[]},{'data':[]}]):
                    for _ in range(3):
                        run.refresh_from_db();bank_services.process_page(run)
            database(import_pages)
            expect(page.get_by_text('Taxa sintética importada',exact=True)).to_be_visible(timeout=15000)
            expect(page.get_by_text('Extrato atualizado e salvo.',exact=False)).to_be_visible()
            page.screenshot(path=str(output/'bling-bank-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'bling-bank-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            with page.expect_response(lambda response: '/atualizar/' in response.url): page.reload()
            self.assertEqual(database(lambda: BlingBankRun.objects.count()),1)
            expect(page.get_by_text('Taxa sintética importada',exact=True)).to_be_visible()
            from django.urls import reverse
            from datetime import timedelta
            page.goto(self.live_server_url+reverse('finance'))
            card = page.locator('[data-bank-summary]')
            expect(card).to_contain_text('-1000,00')
            database(lambda: BlingBankDay.objects.update(checked_at=timezone.now()-timedelta(hours=2)))
            page.get_by_role('button',name='Atualizar todas as contas Bling').click()
            expect(card).to_contain_text('Atualização na fila')
            def complete_bulk():
                run = BlingBankRun.objects.latest('pk')
                with patch('apps.integrations.bling.read',return_value={'data':[]}):
                    for _ in range(2):
                        run.refresh_from_db()
                        bank_services.process_page(run)
            database(complete_bulk)
            expect(card).to_contain_text('Saldo conferido',timeout=15000)
            self.assertEqual(errors,[])
            browser.close()

    def test_grouped_money_partial_payment_and_due_schedule(self):
        from playwright.sync_api import sync_playwright, expect
        from uuid import uuid4
        from .services import create_title
        from .models import DuePayment
        today=timezone.localdate();Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('partial-browser')
        account=save_account(actor=actor,data=dict(name='Banco parcial',kind='BANK',opening_date=today,opening_balance=Decimal('2000000')))
        title=create_title(actor=actor,key=uuid4(),data=dict(direction='PAY',description='Despesa parcial sintética',date=today,due_date=today,amount=Decimal('13000'),category='OTHER',account=account))
        client=Client();client.force_login(actor);Path('artifacts').mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(self.live_server_url+'/financeiro/titulos/')
            page.get_by_role('link',name='Baixar total ou parcial',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            expect(modal.locator('#id_principal')).to_have_value('13.000,00')
            principal=modal.locator('#id_principal');principal.click();principal.press_sequentially('100000')
            expect(principal).to_have_value('1.000,00')
            expect(modal.locator('#id_actual')).to_have_value('1.000,00')
            modal.get_by_role('button',name='Confirmar liquidação',exact=True).click()
            expect(page.locator('#action-modal')).not_to_be_visible()
            expect(page.locator('tbody')).to_contain_text('12.000,00')
            page.get_by_role('link',name='Pagar no vencimento',exact=True).click()
            expect(modal.locator('#id_account')).to_have_value(str(account.pk))
            modal.get_by_role('button',name='Confirmar pagamento',exact=True).click()
            expect(page.locator('#action-modal')).not_to_be_visible()
            page.goto(self.live_server_url+'/financeiro/transferir/')
            amount=page.locator('#id_amount');amount.click();amount.press_sequentially('130000000')
            expect(amount).to_have_value('1.300.000,00')
            self.assertEqual(page.locator('form.panel').evaluate("f=>new FormData(f).get('amount')"),'1300000.00')
            page.screenshot(path='artifacts/grouped-money-desktop.png',full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path='artifacts/grouped-money-mobile.png',full_page=True)
            self.assertEqual(errors,[]);browser.close()
        title.refresh_from_db();self.assertEqual(title.remaining,Decimal('0'))
        self.assertEqual(title.operations.count(), 2)
        self.assertEqual(DuePayment.objects.get(title=title).operation.principal, Decimal('12000'))

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_agro_bank_statement_owner_and_background_refresh(self):
        from django.urls import reverse
        from playwright.sync_api import sync_playwright, expect
        from apps.integrations.models import BlingConnection, BlingBankAccount, BlingBankLink
        today = timezone.localdate()
        Company.objects.update_or_create(pk=1, defaults={})
        Company.objects.update_or_create(pk=2, defaults={'active':True, 'cnpj':'12345678000299'})
        actor = User.objects.create_superuser('bank-agro-browser')
        Account.objects.create(name='Outra empresa', kind='BANK', opening_date=today)
        account = Account.objects.create(company_id=2, name='Banco Agro', kind='BANK', opening_date=today)
        conn = BlingConnection.objects.create(pk=2, company_id=2, issuer='12345678000299', tokens='synthetic')
        external = BlingBankAccount.objects.create(connection=conn, external_id='12', description='Agro externa')
        link = BlingBankLink.objects.create(account=account, external=external, actor=actor, start_date=today)
        self.client.force_login(actor)
        self.client.post(reverse('company_context'), {'company':'2'})
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={'width':390, 'height':844})
            context.add_cookies([{'name':'sessionid','value':self.client.cookies['sessionid'].value,
                                  'url':self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('agro_accounts'))
            with page.expect_response(lambda r: '/atualizar/' in r.url, timeout=8000) as refresh:
                page.get_by_role('link', name='Conferir com Bling').click()
            self.assertEqual(refresh.value.status, 200)
            page.get_by_role('link', name='Abrir nesta página', exact=True).click()
            expect(page.locator('#bank-account option')).to_have_count(1)
            expect(page.locator('#bank-account')).to_contain_text('Banco Agro')
            page.get_by_role('link', name='Extrato MVet', exact=True).click()
            expect(page).to_have_url(self.live_server_url + reverse('agro_statement', args=[account.pk]))
            page.get_by_role('link', name='Lançar entrada ou saída', exact=True).click()
            modal = page.frame_locator('#action-modal-frame')
            expect(modal.get_by_role('heading', name='Lançar em Banco Agro')).to_be_visible()
            expect(modal.locator('input[name="company"]')).to_have_value('2')
            expect(modal.locator('#id_category option[value="OPERATING"]')).to_have_count(0)
            expect(modal.locator('#id_category option[value="REIMBURSEMENT"]')).to_have_count(1)
            browser.close()
        self.assertEqual(link.runs.count(), 1)
