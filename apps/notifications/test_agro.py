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
        link = self.client.get(self.api).json()['results'][0]['url']
        self.assertEqual(link, reverse('product_detail', args=[self.product.pk]) + '?origin_company=2')
        self.assertEqual(self.client.get(link).status_code, 200)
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
        self.assertEqual(self.client.get(link).status_code, 409)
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
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True, rules={})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(reverse('notification_configuration')).status_code, 403)
        self.assertEqual(self.client.get(self.api).json()['count'], 0)
        grant.rules = {'core.view_stock':True}
        grant.save()
        self.assertContains(self.client.get(reverse('notifications')), 'class="notification-bell"')
        self.assertEqual([n['kind'] for n in self.client.get(self.api).json()['results']], ['STOCK'])

    def test_scoped_configuration_manual_refresh_and_history(self):
        from apps.core.models import AuditLog
        from .models import AgroAlertConfiguration, AlertConfiguration
        CompanyProductPolicy.objects.create(company_id=2, product=self.product, minimum=2)
        configure = reverse('notification_configuration')
        process = reverse('notification_refresh')
        refresh()
        primary = AlertConfiguration.objects.values().get(pk=1)
        prior = Notification.objects.values().get(company_id=1)
        page = self.client.get(configure)
        self.assertContains(page, 'MVet Agro')
        self.assertNotContains(page, 'backup')
        data = {'alert_company':2, 'margin':'on', 'due':'on', 'due_days':8}
        self.assertEqual(self.client.post(configure, dict(data, backup='on')).status_code, 400)
        self.assertEqual(self.client.post(configure, dict(data, alert_company=[1,2])).status_code, 409)
        self.assertRedirects(self.client.post(configure, data), configure)
        self.assertEqual(self.client.get(self.api).json()['count'], 0)
        for _ in range(2):
            self.assertRedirects(self.client.post(process, {'alert_company':2}), reverse('notifications'))
        historical = Notification.objects.get(company_id=2)
        self.assertFalse(historical.active)
        self.assertIsNotNone(historical.resolved_at)
        self.assertEqual(AgroAlertConfiguration.objects.get().due_days, 8)
        self.assertEqual(AlertConfiguration.objects.values().get(pk=1), primary)
        self.assertEqual(Notification.objects.values().get(company_id=1), prior)
        self.assertTrue(AuditLog.objects.filter(entity='notifications.AgroAlertConfiguration',
                                               operation='notification_configuration').exists())
        self.assertEqual(AuditLog.objects.filter(entity='core.Company', entity_id='2',
                                                operation='notification_refresh').count(), 2)
        self.assertRedirects(self.client.post(configure, dict(data, stock='on')), configure)
        resolved = self.client.get(self.api, {'state':'resolved'}).json()
        self.assertEqual(resolved['company_id'], 2)
        self.assertEqual(resolved['results'][0]['id'], historical.pk)
        self.client.post(process, {'alert_company':2})
        self.assertEqual(self.client.get(self.api).json()['results'][0]['revision'], 2)
        self.assertEqual(Notification.objects.filter(company_id=2).count(), 1)
        self.select('1')
        self.assertEqual(self.client.post(configure, data).status_code, 409)
        self.assertEqual(self.client.post(process, {'alert_company':2}).status_code, 409)
        other = AgroAlertConfiguration.objects.values().get()
        self.assertEqual(self.client.post(process, {'alert_company':1}).status_code, 302)
        self.assertEqual(AgroAlertConfiguration.objects.values().get(), other)
        self.select('group')
        self.assertEqual(self.client.get(configure).status_code, 403)
        self.assertEqual(self.client.post(process, {'alert_company':2}).status_code, 403)

    def test_rules_database_limits_and_revoked_management(self):
        from .models import AgroAlertConfiguration
        from django.contrib.auth.models import Permission
        self.assertFalse(Permission.objects.filter(content_type__app_label='notifications',
                                                  content_type__model='agroalertconfiguration').exists())
        configure = reverse('notification_configuration')
        process = reverse('notification_refresh')
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.manage_alerts':True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(configure).status_code, 200)
        self.assertContains(self.client.get(reverse('notifications')), process)
        self.assertEqual(self.client.post(process, {'alert_company':2}).status_code, 302)
        self.assertEqual(self.client.get(self.api).json()['count'], 0)
        for changes in ({'company_id':1}, {'due_days':91}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                AgroAlertConfiguration.objects.update(**changes)
        grant.rules = {'core.view_stock':True}
        grant.save()
        self.assertEqual(self.client.post(process, {'alert_company':2}).status_code, 403)
        self.assertEqual(self.client.post(configure, {'alert_company':2, 'due_days':9}).status_code, 403)
        self.assertNotContains(self.client.get(reverse('notifications')), process)
