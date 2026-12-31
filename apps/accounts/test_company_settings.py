from decimal import Decimal
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.core.models import AuditLog, Company
from apps.core.services import update_company
from .access import choices
from .company_access import has_company_permission
from .company_context import CompanyScope
from .models import UserCompanyAccess


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class CompanySettingsTests(TestCase):
    def setUp(self):
        self.primary, _ = Company.objects.update_or_create(pk=1, defaults={'active':True, 'name':'Empresa matriz'})
        self.agro, _ = Company.objects.update_or_create(pk=2, defaults={'cnpj':'12345678000299', 'active':True, 'name':'Empresa secundária'})
        self.employee = User.objects.create_user('operador-contexto')
        self.master = User.objects.create_superuser('gestor-contexto')
        self.grant = UserCompanyAccess.objects.create(user=self.employee, company=self.agro,
            rules={'core.manage_configuration':True})
        self.client.force_login(self.employee)
        self.config = reverse('configuration')
        self.selector = reverse('company_context')
        self.data = dict(settings_company=2, settings_revision=self.agro.revision,
                         name=self.agro.name, minimum_margin='8,75')

    def select(self, value):
        self.assertEqual(self.client.post(self.selector, {'company':value}).status_code, 302)

    def test_agro_only_login_chooses_without_primary_fallback(self):
        self.client.logout()
        self.employee.set_password('Acesso-Local!95374')
        self.employee.save()
        response = self.client.post(reverse('login'), {'username':self.employee.username,
            'password':'Acesso-Local!95374'}, follow=True)
        self.assertEqual(response.request['PATH_INFO'], self.selector)
        self.assertNotContains(response, self.primary.name)
        self.assertNotIn('company_selection', self.client.session)
        self.assertEqual(self.client.get(self.config).status_code, 403)
        self.assertEqual(self.client.post(self.selector, {'company':[1,2]}).status_code, 403)
        self.select('2')
        self.assertRedirects(self.client.get(reverse('home')), self.selector)
        self.assertContains(self.client.get(self.selector), self.config)
        self.grant.rules = {'core.view_dashboard':True}
        self.grant.save()
        self.assertRedirects(self.client.get(reverse('home')), reverse('dashboard'), fetch_redirect_response=False)
        self.grant.active = False
        self.grant.save()
        self.assertRedirects(self.client.get(reverse('home')), self.selector)
        self.assertEqual(self.client.get(reverse('dashboard_api')).status_code, 403)

    def test_employee_password_is_personal_and_audited(self):
        self.employee.set_password('Inicial!84302-Teste')
        self.employee.save()
        self.client.force_login(self.employee)
        self.select('2')
        url = reverse('password_change')
        self.assertContains(self.client.get(url), 'todas as empresas')
        secret = 'Segunda!482603-Teste'
        self.assertRedirects(self.client.post(url, dict(old_password='Inicial!84302-Teste',
            new_password1=secret, new_password2=secret)), reverse('home'), fetch_redirect_response=False)
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.check_password(secret))
        self.assertEqual(self.client.session['company_selection'], '2')
        self.assertEqual(self.client.get(self.config).status_code, 200)
        self.assertEqual(AuditLog.objects.filter(actor=self.employee, operation='change_password').count(), 1)
        self.assertFalse(UserCompanyAccess.objects.filter(user=self.employee, company_id=1).exists())

    def test_settings_owner_revision_and_revocation(self):
        self.select('2')
        before = Company.objects.values().get(pk=1)
        page = self.client.get(self.config)
        self.assertContains(page, self.agro.name)
        self.assertNotContains(page, self.primary.name)
        self.assertNotContains(page, reverse('notification_configuration'))
        self.assertNotContains(page, reverse('user_access_list'))
        for fields in [dict(settings_company=1), dict(settings_company=[2,2]), dict(settings_revision=[0,0])]:
            self.assertEqual(self.client.post(self.config, dict(self.data, **fields)).status_code, 409)
        self.assertRedirects(self.client.post(self.config, self.data), self.config)
        self.assertEqual(self.client.post(self.config, self.data).status_code, 409)
        self.agro.refresh_from_db()
        self.assertEqual(self.agro.minimum_margin, Decimal('8.75'))
        self.assertEqual(Company.objects.values().get(pk=1), before)
        self.assertEqual(AuditLog.objects.get(operation='update_configuration').entity_id, '2')
        UserCompanyAccess.objects.create(user=self.employee, company=self.primary,
            rules={'core.manage_configuration':True})
        self.select('1')
        self.assertEqual(self.client.post(self.config, self.data).status_code, 409)
        self.assertEqual(Company.objects.values().get(pk=1), before)
        self.select('2')
        self.grant.active = False
        self.grant.save()
        self.assertEqual(self.client.post(self.config, self.data).status_code, 403)
        self.employee._mvet_company_scope = CompanyScope((2,))
        with self.assertRaises(PermissionDenied):
            update_company(actor=self.employee, expected_revision=self.agro.revision,
                           name='Mudança bloqueada', minimum_margin=Decimal(1))

    def test_menu_and_global_grant_form_identity(self):
        self.client.force_login(self.master)
        self.select('2')
        page = self.client.get(self.config)
        for name in ('agro_chart', 'agro_commission_settings', 'notification_configuration'):
            self.assertContains(page, reverse(name))
        for kind in ('canais', 'impostos'):
            self.assertContains(page, reverse('agro_sales_configuration', args=[kind]))
        base = reverse('company_user_access', args=[self.employee.pk,2])
        primary_url = reverse('company_user_access', args=[self.employee.pk,1])
        marker = self.client.get(base).context['access_target']
        data = dict(access_target=marker, revision=self.grant.revision, active='on',
                    permissions=['core.view_sales_report'])
        self.assertEqual(self.client.post(primary_url, data).status_code, 409)
        self.assertEqual(self.client.post(base, dict(data,access_target=[marker,marker])).status_code, 409)
        self.assertRedirects(self.client.post(base, data), base)
        self.assertEqual(self.client.post(base, data).status_code, 200)
        self.assertFalse(has_company_permission(self.employee, 1, 'core.view_sales_report'))
        self.assertTrue(has_company_permission(self.employee, 2, 'core.view_sales_report'))
        self.select('group')
        for url in [self.config, reverse('password_change'), base, reverse('employee_new')]:
            self.assertEqual(self.client.post(url, data).status_code, 403)

    def test_every_explicit_permission_is_independent(self):
        codes = {key for key, label in choices()}
        self.assertTrue({'core.view_costs', 'core.view_own_commissions', 'core.review_bling',
                         'core.operate_crm','core.export_sales', 'core.manage_alerts'} <= codes)
        primary = UserCompanyAccess.objects.create(user=self.employee, company=self.primary)
        for owner, grant in ((1,primary),(2,self.grant)):
            grant.rules = {key:owner == 2 for key in codes}
            grant.save()
        for owner in (1,2):
            self.employee._mvet_company_scope = CompanyScope((owner,))
            for code in codes:
                with self.subTest(owner=owner, code=code):
                    self.assertEqual(self.employee.has_perm(code), owner == 2)
                    self.assertEqual(has_company_permission(self.employee, owner, code), owner == 2)
        self.employee._mvet_company_scope = CompanyScope((1,))
        self.assertFalse(has_company_permission(self.employee, 2, 'core.view_costs'))
        primary.inherit_legacy = True
        primary.save()
        self.employee._mvet_company_scope = CompanyScope((2,))
        self.assertFalse(has_company_permission(self.employee, 1, 'core.view_finance'))
        self.employee._mvet_company_scope = CompanyScope((1,2), True)
        self.assertFalse(any(self.employee.has_perm(code) for code in codes))


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class ConcurrentSettings(TransactionTestCase):
    def test_only_one_writer_per_revision(self):
        agro, _ = Company.objects.update_or_create(pk=2, defaults={'cnpj':'12345678000299', 'active':True})
        employee = User.objects.create_user('operador-concorrente')
        UserCompanyAccess.objects.create(user=employee, company=agro, rules={'core.manage_configuration':True})
        gate = Barrier(2)

        def change(margin):
            close_old_connections()
            try:
                actor = User.objects.get(pk=employee.pk)
                actor._mvet_company_scope = CompanyScope((2,))
                gate.wait(timeout=10)
                update_company(actor=actor, expected_revision=agro.revision,
                               name=agro.name, minimum_margin=Decimal(margin))
                return True
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(change, [5,8])), [False, True])
        agro.refresh_from_db()
        self.assertIn(agro.minimum_margin, (5,8))
        self.assertEqual(AuditLog.objects.filter(operation='update_configuration').count(), 1)
