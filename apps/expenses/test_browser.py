import os
import re
from decimal import Decimal
from pathlib import Path
from unittest import skipUnless
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from django.contrib.auth.models import User
from django.utils import timezone
from apps.core.models import Company
from apps.finance.models import FinancialEntry, FinancialTitle
from apps.finance.services import save_account
from apps.reporting.tests import ReportingFixture
from .models import Expense
from .services import save_category, save_rule


@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance is enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class ExpenseBrowser(StaticLiveServerTestCase):
    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_agro_manual_expense_payment_and_daily_cash(self):
        from django.urls import reverse
        from playwright.sync_api import sync_playwright, expect
        from apps.finance.models import FinancialAccount
        from .models import ChartOfAccount
        today = timezone.localdate()
        Company.objects.update_or_create(pk=1, defaults={})
        Company.objects.update_or_create(pk=2, defaults={'active':True, 'cnpj':'12345678000299'})
        account = FinancialAccount.objects.create(company_id=2, name='Conta Agro', kind='BANK',
                                                  opening_date=today, opening_balance=500)
        rent = ChartOfAccount.objects.create(company_id=2, code='04', name='Aluguel', nature='OPERATING')
        self.client.force_login(User.objects.create_superuser('agro-cash-browser'))
        session = self.client.session
        session['company_selection'] = '2'
        session.save()
        output = Path('artifacts')
        output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={'width':1440,'height':1000}, locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':self.client.cookies['sessionid'].value,
                                  'url':self.live_server_url}])
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda err:errors.append(str(err)))
            page.goto(self.live_server_url + reverse('agro_expenses'))
            page.get_by_role('link', name='Nova despesa', exact=True).click()
            page.locator('#id_description').fill('Aluguel Agro')
            page.locator('#id_amount').fill('100')
            page.locator('#id_category').select_option(str(rent.pk))
            page.locator('#id_account').select_option(str(account.pk))
            page.get_by_role('button', name='Registrar despesa').click()
            page.get_by_role('link', name='Pagar total ou parcialmente').click()
            expect(page.locator('#id_account')).to_have_value(str(account.pk))
            page.locator('#id_principal').fill('40')
            page.locator('#id_actual').fill('40')
            page.get_by_role('button', name='Registrar pagamento').click()
            page.get_by_text('Pagamento registrado na Agro.', exact=True).wait_for()
            page.goto(self.live_server_url + reverse('agro_cash_flow'))
            expect(page.locator('#id_mode')).to_have_value('actual')
            expect(page.locator('.card').first).to_contain_text('460,00')
            page.locator('#id_mode').select_option('projected')
            page.get_by_role('button', name='Consultar', exact=True).click()
            expect(page.locator('.card').last).to_contain_text('400,00')
            page.screenshot(path=str(output/'agro-cash-desktop.png'), full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.screenshot(path=str(output/'agro-cash-mobile.png'), full_page=True)
            page.get_by_role('link', name='Aluguel Agro', exact=True).click()
            page.get_by_role('link', name='Abrir despesa', exact=True).click()
            expect(page.get_by_role('heading', name='Aluguel Agro')).to_be_visible()
            self.assertEqual(errors, [])
            browser.close()
        self.assertEqual(FinancialEntry.objects.get().amount, -40)

    def test_suggested_code_and_optional_counterparty_with_category_search(self):
        from playwright.sync_api import sync_playwright, expect
        Company.objects.update_or_create(pk=1, defaults={})[0];actor=User.objects.create_superuser('expense-form-browser')
        root=save_category(actor=actor,data=dict(code='04',name='Despesas operacionais',nature='OPERATING',postable=False))
        root_id=str(root.pk)
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            page.goto(self.live_server_url+'/despesas/categorias/nova/')
            expect(page.locator('#id_code')).to_have_value('05')
            page.locator('#id_parent').select_option(root_id)
            expect(page.locator('#id_code')).to_have_value('04.01')
            page.locator('#id_code').fill('04.15')
            page.locator('#id_parent').select_option('')
            expect(page.locator('#id_code')).to_have_value('04.15')
            page.locator('#id_parent').select_option(root_id)
            page.get_by_role('button',name='Usar código sugerido').click()
            expect(page.locator('#id_code')).to_have_value('04.01')
            page.locator('#id_name').fill('Contabilidade')
            page.screenshot(path=str(output/'expense-category-desktop.png'),full_page=True)
            page.get_by_role('button',name='Salvar configuração').click()
            page.get_by_text('Configuração salva. Despesas anteriores foram preservadas.',exact=True).wait_for()
            page.goto(self.live_server_url+'/despesas/nova/')
            page.locator('#id_description').fill('Serviço sem cadastro')
            page.locator('#id_amount').fill('150')
            page.locator('#id_counterparty').fill('Prestador avulso')
            page.locator('#category-search').fill('contabilidade')
            page.locator('#id_category').select_option(label='04.01 · Despesas operacionais / Contabilidade')
            selected=page.locator('#id_category').input_value()
            page.locator('#category-search').fill('sem resultado')
            expect(page.locator('#id_category')).to_have_value(selected)
            page.locator('#category-search').fill('')
            page.screenshot(path=str(output/'expense-new-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'expense-new-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.get_by_role('button',name='Registrar despesa',exact=True).click()
            page.get_by_role('heading',name='Serviço sem cadastro',exact=True).wait_for()
            self.assertEqual(errors,[]);browser.close()
        obj=Expense.objects.get();self.assertIsNone(obj.supplier_id)
        self.assertEqual(obj.counterparty,'Prestador avulso');self.assertEqual(obj.category.code,'04.01')
        self.assertEqual(obj.title.amount,150);self.assertFalse(FinancialEntry.objects.exists())

    def test_classification_payment_and_monthly_recurrence(self):
        from playwright.sync_api import sync_playwright
        today=timezone.localdate();Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('expense-browser')
        category=save_category(actor=actor,data=dict(code='04',name='Contabilidade',nature='OPERATING'))
        save_rule(actor=actor,data=dict(name='Honorários',field='description',operator='CONTAINS',value='contabilidade',category=category))
        save_account(actor=actor,data=dict(name='Conta de teste',kind='BANK',opening_date=today,opening_balance=Decimal('1000')))
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1050},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            page.goto(self.live_server_url+'/despesas/nova/')
            page.get_by_label('Descrição:',exact=True).fill('Contabilidade mensal')
            page.get_by_label('Valor (R$):',exact=True).fill('100')
            page.get_by_label('Conta prevista:',exact=True).select_option(label='Conta de teste')
            page.get_by_label('Despesa recorrente mensal:',exact=True).check()
            page.get_by_role('button',name='Registrar despesa',exact=True).click()
            page.get_by_role('heading',name='Contabilidade mensal',exact=True).wait_for()
            detail_url=page.url
            page.get_by_role('link',name='Pagar total ou parcialmente',exact=True).click()
            page.frame_locator('#action-modal-frame').get_by_role('button',name='Confirmar liquidação',exact=True).click()
            page.get_by_text('Operação financeira confirmada.',exact=True).wait_for()
            page.goto(detail_url)
            page.screenshot(path=str(output/'expense-detail-desktop.png'),full_page=True)
            page.get_by_role('link',name='Preparar próximos meses',exact=True).click()
            page.get_by_label('Próximos meses (1 a 24):',exact=True).fill('2')
            page.get_by_role('button',name='Revisar prévia',exact=True).click()
            page.get_by_role('button',name='Confirmar geração',exact=True).click()
            page.get_by_text('2 despesas geradas. Ocorrências existentes não foram duplicadas.',exact=True).wait_for()
            page.goto(self.live_server_url+'/despesas/')
            from playwright.sync_api import expect
            summary=page.get_by_role('region',name='Resumo das despesas')
            expect(page.locator('#id_period')).to_have_value('month')
            expect(page.locator('#id_status')).to_have_value('pending')
            expect(summary).to_contain_text('0,00')
            page.locator('#id_period').select_option('')
            expect(page).to_have_url(re.compile('period=&'))
            expect(page).to_have_url(re.compile('status=pending'))
            expect(summary).to_contain_text('200,00')
            page.locator('#id_status').select_option('paid')
            expect(page).to_have_url(re.compile('status=paid'))
            expect(summary).to_contain_text('100,00')
            page.locator('#id_q').fill('Nada encontrado')
            expect(page.locator('tbody')).to_contain_text('Nenhuma despesa encontrada.')
            page.get_by_role('link',name='Limpar filtros',exact=True).click()
            expect(summary).to_contain_text('0,00')
            expect(page.locator('#id_period')).to_have_value('month')
            expect(page.locator('#id_status')).to_have_value('pending')
            page.screenshot(path=str(output/'expense-summary-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'expense-summary-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.get_by_role('link',name='Relatório por competência',exact=True).click()
            page.get_by_role('heading',name='Despesas por competência',exact=True).wait_for()
            page.screenshot(path=str(output/'expense-report-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(output/'expense-report-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            self.assertEqual(errors,[]);browser.close()
        self.assertEqual(Expense.objects.count(),3);self.assertEqual(FinancialTitle.objects.count(),3)
        self.assertEqual(FinancialEntry.objects.count(),1)
        obj=Expense.objects.get(recurrence_of__isnull=True)
        self.assertEqual(obj.classification,'RULE')
        obj.title.refresh_from_db();self.assertEqual(obj.title.remaining,0)
        self.assertEqual(sum(x.title.remaining for x in obj.occurrences.select_related('title')),200)


    def test_edit_expense_and_bulk_payment_preserving_categories(self):
        from uuid import uuid4
        from .services import create_expense
        from playwright.sync_api import sync_playwright, expect
        today=timezone.localdate();Company.objects.update_or_create(pk=1, defaults={})[0]
        actor=User.objects.create_superuser('expense-edit-bulk-browser')
        account=save_account(actor=actor,data=dict(name='Conta do lote',kind='BANK',opening_date=today,opening_balance=Decimal('1000')))
        first=save_category(actor=actor,data=dict(code='04',name='Serviços',nature='OPERATING'))
        second=save_category(actor=actor,data=dict(code='05',name='Estrutura',nature='OPERATING'))
        for description,amount,category in [('Despesa A','100',first),('Despesa B','75',second)]:
            create_expense(actor=actor,key=uuid4(),data=dict(description=description,amount=Decimal(amount),category=category,
                competence=today,document_date=today,due_date=today,account=account))
        client=Client();client.force_login(actor);output=Path('artifacts');output.mkdir(exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000},locale='pt-BR')
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            page.goto(self.live_server_url+'/despesas/')
            expect(page.locator('.expense-row-today')).to_have_count(2)
            expect(page.locator('.expense-default-notice')).to_contain_text('Pendentes do mês atual')
            page.screenshot(path=str(output/'expense-pending-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'expense-pending-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.set_viewport_size({'width':1440,'height':1000})
            page.get_by_role('link',name='Despesa A',exact=True).click()
            page.get_by_role('link',name='Editar despesa',exact=True).click()
            modal=page.frame_locator('#action-modal-frame')
            modal.locator('#id_description').fill('Despesa A corrigida')
            modal.locator('#id_amount').fill('125')
            modal.locator('#id_reason').fill('Valor conferido no documento')
            modal.get_by_role('button',name='Salvar alterações',exact=True).click()
            expect(page.get_by_role('heading',name='Despesa A corrigida',exact=True)).to_be_visible()
            expect(page.get_by_role('heading',name='Histórico de alterações',exact=True)).to_be_visible()
            page.screenshot(path=str(output/'expense-edited-history.png'),full_page=True)
            page.goto(self.live_server_url+'/despesas/')
            page.get_by_role('checkbox',name='Selecionar pendentes desta página').check()
            page.get_by_role('button',name='Baixar selecionadas',exact=True).click()
            expect(page.get_by_text('Total a baixar: R$ 200,00',exact=True)).to_be_visible()
            page.locator('#id_account').select_option(label='Conta do lote')
            page.get_by_role('button',name='Conferir baixa',exact=True).click()
            expect(page.locator('tbody')).to_contain_text('Serviços')
            expect(page.locator('tbody')).to_contain_text('Estrutura')
            page.screenshot(path=str(output/'expense-bulk-preview-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'expense-bulk-preview-mobile.png'),full_page=True)
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.get_by_role('button',name='Confirmar baixa de 2 despesas',exact=True).click()
            expect(page.get_by_text('2 despesas baixadas na conta e data selecionadas. Categorias preservadas.',exact=True)).to_be_visible()
            expect(page.locator('[name="expense_ids"]')).to_have_count(0)
            self.assertEqual(errors,[]);browser.close()
        self.assertEqual(FinancialEntry.objects.count(),2)
        self.assertEqual(sum(FinancialEntry.objects.values_list('amount',flat=True)),Decimal('-200'))
        self.assertEqual(list(Expense.objects.order_by('pk').values_list('category_id',flat=True)),[first.pk,second.pk])

@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance is enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class PurchaseExpenseBrowser(ReportingFixture,StaticLiveServerTestCase):
    def test_modal_correction_and_one_obligation_for_two_selected_items(self):
        from uuid import uuid4
        from playwright.sync_api import sync_playwright, expect
        from django.urls import reverse
        from apps.purchases.models import Supplier
        from apps.purchases.services import save_draft, confirm

        supplier = Supplier.objects.create(legal_name='Fornecedor de teste')
        lines = [dict(product_id=None,quantity=Decimal(1),unit_cost=Decimal(value),moves_stock=False,
                      name='Consumo '+value,category_id=self.category.pk) for value in ('200','43.20')]
        purchase = save_draft(actor=self.actor,key=uuid4(),data=dict(supplier=supplier,document='12091',
            series='2',date=self.today,location=self.location,discount=Decimal(0),freight=Decimal(0),
            other_costs=Decimal(0),notes=''),items=lines,installments=[(self.today,Decimal('243.20'),'')])
        confirm(actor=self.actor,purchase_id=purchase.pk,revision=purchase.revision)
        client=Client()
        client.force_login(self.actor)
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            page=browser.new_page()
            page.context.add_cookies([dict(name='sessionid',value=client.cookies['sessionid'].value,url=self.live_server_url)])
            page.goto(self.live_server_url+reverse('expenses')+'?origin=Compra')
            page.get_by_role('link',name='NF 12091 / 2').first.click()
            frame=page.frame_locator('#action-modal-frame')
            expect(frame.get_by_role('heading',name='Compra 12091 / 2')).to_be_visible()
            page.locator('#action-modal-close').click()
            page.get_by_role('link',name='Corrigir categoria e competência').first.click()
            frame.get_by_label('Motivo da correção').fill('Conferência do período de consumo')
            frame.get_by_role('button',name='Salvar correção').click()
            expect(page.locator('#action-modal')).not_to_be_visible()
            page.locator('#expense-select-all').check()
            page.get_by_role('button',name='Baixar selecionadas').click()
            expect(page.get_by_text('Total a baixar: R$ 243,20')).to_be_visible()
            expect(page.locator('tbody tr')).to_have_count(1)
            browser.close()
