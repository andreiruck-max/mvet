import os
from unittest import skipUnless
from pathlib import Path
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from django.urls import reverse
from apps.core.models import Company


@skipUnless(os.environ.get('MVET_BROWSER_TESTS')=='1','Browser acceptance enabled in CI')
@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class EmployeeAccessBrowser(StaticLiveServerTestCase):
    def test_master_profile_creation_search_save_and_employee_denial(self):
        from playwright.sync_api import sync_playwright, expect
        master=User.objects.create_superuser('master_settings')
        Company.objects.update_or_create(pk=1, defaults={})[0]
        client=Client();client.force_login(master)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(self.live_server_url+reverse('configuration'))
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/mvet20-settings-desktop.png',full_page=True)
            page.get_by_role('link',name='Funcionários e permissões',exact=False).click()
            page.get_by_role('link',name='Cadastrar funcionário',exact=True).click()
            page.locator('#id_username').fill('employee_browser')
            page.locator('#id_first_name').fill('Funcionário teste')
            page.locator('#id_password1').fill('Synthetic-Employee-Browser-846!')
            page.locator('#id_password2').fill('Synthetic-Employee-Browser-846!')
            page.get_by_role('button',name='Cadastrar e definir acessos').click()
            page.locator('#access-profile').select_option('commercial')
            page.get_by_role('button',name='Aplicar à seleção').click()
            expect(page.locator('#access-summary')).to_contain_text('5 permissões')
            page.get_by_label('Localizar uma permissão',exact=True).fill('custos')
            expect(page.locator('.permission-option:visible')).not_to_have_count(0)
            page.get_by_label('Localizar uma permissão',exact=True).fill('')
            page.screenshot(path='artifacts/mvet20-permissions-desktop.png',full_page=True)
            page.get_by_role('button',name='Salvar acessos',exact=True).click()
            page.get_by_text('Acessos salvos.',exact=False).wait_for()
            page.set_viewport_size({'width':390,'height':844})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            page.screenshot(path='artifacts/mvet20-permissions-mobile.png',full_page=True)
            self.assertEqual(errors,[]);browser.close()
        worker=User.objects.get(username='employee_browser')
        self.assertTrue(worker.has_perm('core.confirm_sales'))
        self.assertFalse(worker.has_perm('core.cancel_sales'))
        self.assertFalse(worker.has_perm('core.view_costs'))
        self.assertFalse(worker.has_perm('core.view_finance'))
        client.force_login(worker)
        self.assertEqual(client.get(reverse('configuration')).status_code,403)
        self.assertEqual(client.get(reverse('user_access_list')).status_code,403)

    def test_navigation_accordion_order_persistence_and_bell(self):
        from playwright.sync_api import sync_playwright, expect
        master=User.objects.create_superuser('navigation_master')
        Company.objects.update_or_create(pk=1, defaults={})[0]
        client=Client();client.force_login(master)
        with sync_playwright() as pw:
            browser=pw.chromium.launch();context=browser.new_context(viewport={'width':1440,'height':900})
            context.add_cookies([{'name':'sessionid','value':client.cookies['sessionid'].value,'url':self.live_server_url}])
            page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(self.live_server_url+reverse('configuration'))
            sales=page.locator('[data-menu="sales"]');stock=page.locator('[data-menu="stock"]')
            sales.locator('summary').click();expect(page.locator('.nav-submenu[open]')).to_have_count(1)
            stock.locator('summary').click();expect(page.locator('.nav-submenu[open]')).to_have_count(1)
            expect(sales).not_to_have_attribute('open','')
            expect(page.locator('.topbar').get_by_role('link',name='Notificações')).to_be_visible()
            expect(page.locator('#main-navigation').get_by_role('link',name='Notificações')).to_have_count(0)
            page.get_by_role('button',name='Organizar menu',exact=True).click()
            row=page.locator('#navigation-order li[data-id="stock"]')
            first=page.locator('#navigation-order li').first
            row.drag_to(first,target_position={'x':10,'y':2})
            expect(page.locator('#navigation-order li').first).to_have_attribute('data-id','stock')
            page.reload()
            expect(page.locator('#main-navigation > :is(a,details)').first).to_have_attribute('data-menu','stock')
            page.get_by_label('Encontrar uma tela').fill('parcelas')
            expect(page.locator('#main-navigation').get_by_role('link',name='Parcelas a pagar')).to_be_visible()
            page.get_by_label('Encontrar uma tela').fill('')
            expect(page.locator('.nav-submenu[open]')).to_have_count(1)
            page.set_viewport_size({'width':390,'height':844})
            page.get_by_role('button',name='Menu',exact=True).click()
            page.get_by_role('button',name='Organizar menu',exact=True).click()
            page.get_by_role('button',name='Descer Estoque',exact=True).click()
            expect(page.locator('#navigation-order li').nth(1)).to_have_attribute('data-id','stock')
            page.get_by_role('button',name='Restaurar ordem',exact=True).click()
            expect(page.locator('#navigation-order li').first).not_to_have_attribute('data-id','stock')
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),390)
            Path('artifacts').mkdir(exist_ok=True)
            page.screenshot(path='artifacts/navigation-mobile-order.png',full_page=True)
            self.assertEqual(errors,[]);browser.close()

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_agro_only_settings_navigation(self):
        from playwright.sync_api import sync_playwright
        from apps.accounts.models import UserCompanyAccess
        Company.objects.update_or_create(pk=2, defaults={'cnpj':'12345678000299',
            'active':True, 'name':'Empresa Agro sintética'})
        employee = User.objects.create_user('operador-agro-navegador')
        UserCompanyAccess.objects.create(user=employee, company_id=2,
            rules={'core.manage_configuration':True})
        client = Client()
        client.force_login(employee)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={'width':1366, 'height':900}, locale='pt-BR')
            context.add_cookies([{'name':'sessionid', 'value':client.cookies['sessionid'].value,
                                  'url':self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse('home'))
            self.assertEqual(page.locator('#company-scope option').count(), 1)
            page.locator('#company-scope').select_option('2')
            page.get_by_role('button', name='Selecionar contexto', exact=True).click()
            page.get_by_role('link', name='Configurações da Agro', exact=True).click()
            self.assertEqual(page.locator('#id_name').input_value(), 'Empresa Agro sintética')
            self.assertEqual(page.locator('input[name=settings_company]').input_value(), '2')
            page.locator('#id_minimum_margin').fill('7,50')
            page.get_by_role('button', name='Salvar configurações', exact=True).click()
            page.get_by_text('Configurações salvas.', exact=True).wait_for()
            page.get_by_role('link', name='Senha', exact=True).click()
            page.get_by_role('heading', name='Alterar senha', exact=True).wait_for()
            browser.close()
        self.assertEqual(Company.objects.get(pk=2).minimum_margin, 7.5)

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_context_brand_and_inventory_menu(self):
        from playwright.sync_api import sync_playwright
        Company.objects.update_or_create(pk=1, defaults={'active': True})
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '12345678000299'})
        master = User.objects.create_superuser('navegacao-titulares')
        sessions = []
        for selection, brand in [('1', 'rgb(27, 28, 74)'), ('2', 'rgb(20, 83, 45)'), ('group', 'rgb(51, 65, 85)')]:
            client = Client()
            client.force_login(master)
            session = client.session
            session['company_selection'] = selection
            session.save()
            sessions.append((client.cookies['sessionid'].value, selection, brand))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for cookie, selection, brand in sessions:
                with self.subTest(selection=selection):
                    context = browser.new_context(viewport={'width': 1366, 'height': 900}, locale='pt-BR')
                    context.add_cookies([{'name': 'sessionid', 'value': cookie, 'url': self.live_server_url}])
                    page = context.new_page()
                    page.goto(self.live_server_url + reverse('company_context'))
                    self.assertEqual(page.locator('html').get_attribute('data-company'), selection)
                    self.assertEqual(page.locator('.sidebar').evaluate('e => getComputedStyle(e).backgroundColor'), brand)
                    nav = page.locator('#main-navigation')
                    self.assertEqual(nav.locator(f'a[href="{reverse("inventory_report")}"]').count(), 1)
                    self.assertEqual(nav.locator(f'a[href="{reverse("agro_commission_monthly")}"]').count(),
                                     int(selection == '2'))
                    context.close()
            browser.close()
