from django.contrib.auth.models import User, AnonymousUser
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from apps.core.models import Company
from .models import UserCompanyAccess
from .company_context import resolve_scope


class CompanyContextTests(TestCase):
    def setUp(self):
        Company.objects.get_or_create(pk=1)
        Company.objects.get_or_create(pk=2, defaults={'active':False})
        self.user = User.objects.create_user('scope-test')
        self.master = User.objects.create_superuser('scope-master')

    def test_denies_missing_inactive_or_invalid_context_without_fallback(self):
        for user, selection in [(self.user,1),(self.master,2),(self.master,'bad'),(AnonymousUser(),1)]:
            with self.assertRaises(PermissionDenied):
                resolve_scope(user, selection)

    def test_revocation_is_rechecked_and_group_cannot_write(self):
        grant = UserCompanyAccess.objects.create(user=self.user,company_id=1,active=True,can_view_group=True)
        self.assertEqual(resolve_scope(self.user,'1').require_operation(),1)
        scope = resolve_scope(self.user,'group')
        self.assertEqual(scope.company_ids,(1,))
        with self.assertRaises(PermissionDenied): scope.require_operation()
        grant.active=False;grant.save()
        with self.assertRaises(PermissionDenied): resolve_scope(self.user,1)

    def test_group_requires_explicit_grant(self):
        UserCompanyAccess.objects.create(user=self.user,company_id=1,active=True)
        with self.assertRaises(PermissionDenied): resolve_scope(self.user,'group')
        self.user.is_active=False;self.user.save()
        with self.assertRaises(PermissionDenied): resolve_scope(self.user,1)


from django.test import override_settings, Client
from django.urls import reverse


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class CompanySessionTests(CompanyContextTests):
    def test_session_switch_blocks_legacy_group_routes_and_can_return(self):
        self.client.force_login(self.master)
        url=reverse('company_context')
        self.assertContains(self.client.get(url),'Selecionar contexto')
        self.assertEqual(self.client.post(url,{'company':'group'}).status_code,302)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code,403)
        self.assertEqual(self.client.get(reverse('dashboard_api')).status_code,403)
        self.assertEqual(self.client.post(url,{'company':'1'}).status_code,302)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code,200)

    def test_revoked_grant_invalid_selection_and_csrf(self):
        grant=UserCompanyAccess.objects.create(user=self.user,company_id=1,active=True,rules={'core.view_dashboard':True})
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code,200)
        self.assertEqual(self.client.get(reverse('dre')).status_code,403)
        url=reverse('company_context')
        self.assertEqual(self.client.post(url,{'company':'2'}).status_code,403)
        self.assertNotIn('company_selection',self.client.session)
        grant.active=False;grant.save()
        self.assertEqual(self.client.get(reverse('dashboard')).status_code,403)
        secure=Client(enforce_csrf_checks=True);secure.force_login(self.master)
        self.assertEqual(secure.post(url,{'company':'group'}).status_code,403)


    def test_company_grant_does_not_authorize_object_permissions(self):
        from .backends import AccessBackend
        UserCompanyAccess.objects.create(
            user=self.user, company_id=1, active=True,
            rules={'core.view_dashboard': True},
        )
        self.user._mvet_company_scope = resolve_scope(self.user, '1')
        backend = AccessBackend()
        self.assertTrue(backend.has_perm(self.user, 'core.view_dashboard'))
        self.assertFalse(backend.has_perm(self.user, 'core.view_dashboard', obj=Company.objects.get(pk=1)))

    def test_agro_menu_follows_grants_and_revocation_on_selector(self):
        Company.objects.filter(pk=2).update(active=True, cnpj='12345678000299')
        grant = UserCompanyAccess.objects.create(user=self.user, company_id=2, active=True,
            rules={'core.view_sales_report': True, 'core.review_bling': True})
        self.client.force_login(self.user)
        url = reverse('company_context')
        self.client.post(url, {'company': '2'})
        for path in [url, reverse('agro_sales_report')]:
            page = self.client.get(path)
            self.assertContains(page, 'MVet 3.0')
            self.assertContains(page, reverse('agro_sales_report'))
            self.assertContains(page, 'href="' + reverse('bling_queue') + '"')
            for name in ['sale_new', 'notifications', 'agro_accounts', 'bling_purchase_queue']:
                self.assertNotContains(page, f'href="{reverse(name)}"')
        grant.active = False
        grant.save()
        page = self.client.get(url)
        self.assertNotContains(page, reverse('agro_sales_report'))
        self.assertNotContains(page, 'href="' + reverse('bling_queue') + '"')

    def test_group_menu_and_primary_return(self):
        self.client.force_login(self.master)
        url = reverse('company_context')
        self.client.post(url, {'company': 'group'})
        page = self.client.get(url)
        self.assertContains(page, reverse('group_stock'))
        self.assertNotContains(page, reverse('sale_new'))
        self.assertNotContains(page, reverse('agro_sales_report'))
        self.client.post(url, {'company': '1'})
        self.assertContains(self.client.get(url), reverse('sale_new'))

    def test_inventory_navigation_and_revocation(self):
        Company.objects.filter(pk=2).update(active=True, cnpj='12345678000299')
        rules = {'core.view_stock': True}
        agro = UserCompanyAccess.objects.create(user=self.user, company_id=2, can_view_group=True, rules=rules)
        self.client.force_login(self.user)
        selector = reverse('company_context')
        report = reverse('inventory_report')
        self.client.post(selector, {'company': '2'})
        page = self.client.get(selector)
        self.assertContains(page, 'data-company="2"')
        self.assertContains(page, f'href="{report}"')
        self.assertNotContains(page, reverse('agro_commission_monthly'))
        self.client.post(selector, {'company': 'group'})
        self.assertNotContains(self.client.get(reverse('group_stock')), report)
        self.assertEqual(self.client.get(report).status_code, 403)
        UserCompanyAccess.objects.create(user=self.user, company_id=1, can_view_group=True,
                                         inherit_legacy=False, rules=rules)
        page = self.client.get(selector)
        self.assertContains(page, 'data-company="group"')
        self.assertContains(page, f'href="{report}"')
        self.assertContains(self.client.get(reverse('group_stock')), report)
        self.assertEqual(self.client.get(report, {'export': 'xlsx'}).status_code, 403)
        agro.rules = {}
        agro.save()
        self.assertNotContains(self.client.get(reverse('group_stock')), report)
        self.assertEqual(self.client.get(report).status_code, 403)
