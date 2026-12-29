from django.db import transaction, IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.products.models import CompanyProductPolicy
from apps.reporting.tests import ReportingFixture
from .models import Notification, NotificationRead, NotificationPreference
from .services import refresh


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroAlerts(ReportingFixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'active':True, 'cnpj':'12345678000299'})
        self.product.minimum = 11
        self.product.save(update_fields=['minimum'])
        self.client.force_login(self.actor)
        self.select('2')
        self.api = reverse('notifications_api')

    def select(self, company):
        self.client.post(reverse('company_context'), {'company':company})

    def test_stock_read_and_preference_by_owner(self):
        refresh()
        self.assertFalse(Notification.objects.filter(company_id=2).exists())
        policy = CompanyProductPolicy.objects.create(company_id=2, product=self.product, minimum=2)
        refresh()
        refresh()
        first, second = Notification.objects.filter(kind='STOCK').order_by('company_id')
        self.assertContains(self.client.get(reverse('notifications')), 'Estoque mínimo')
        self.assertEqual(self.client.get(self.api).json()['results'][0]['url'], reverse('agro_inventory'))
        data = {'alert_company':'2', 'revision':1}
        self.assertEqual(self.client.post(reverse('notification_read', args=[first.pk]), data).status_code, 404)
        self.assertEqual(self.client.post(reverse('notification_read', args=[second.pk]), data).status_code, 302)
        self.assertTrue(self.client.get(self.api).json()['results'][0]['read'])
        self.assertEqual(NotificationRead.objects.get().company_id, 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            NotificationRead.objects.create(company_id=1, notification=second, user=self.operator, revision=1)
        prefs = reverse('notification_preferences')
        self.assertEqual(self.client.post(prefs, {'alert_company':'2'}).status_code, 302)
        self.assertEqual(self.client.get(self.api).json()['count'], 0)
        self.select('1')
        self.assertEqual(self.client.post(prefs, {'alert_company':'2'}).status_code, 409)
        self.assertFalse(NotificationPreference.objects.filter(company_id=1).exists())
        self.assertFalse(self.client.get(self.api).json()['results'][0]['read'])
        policy.minimum = 0
        policy.save()
        refresh()
        self.assertEqual(Notification.objects.get(active=True).pk, first.pk)
        self.select('group')
        self.assertEqual(self.client.get(self.api).status_code, 403)

    def test_grants_and_no_primary_finance_or_backup(self):
        self.title()
        CompanyProductPolicy.objects.create(company_id=2, product=self.product, minimum=2)
        refresh()
        self.assertEqual(self.client.get(reverse('notification_configuration')).status_code, 403)
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True, rules={})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(self.api).json()['count'], 0)
        grant.rules = {'core.view_stock':True}
        grant.save()
        self.assertContains(self.client.get(reverse('notifications')), 'class="notification-bell"')
        self.assertEqual([n['kind'] for n in self.client.get(self.api).json()['results']], ['STOCK'])
