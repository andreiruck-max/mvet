from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.company_context import CompanyScope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import AuditLog, Company
from .models import SalesChannel, TaxRule
from .services import save_configuration
from .taxes import effective_terms
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroConfigurationTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '12345678000299'})
        self.client.force_login(self.actor)
        self.select('2')
        self.channels = reverse('agro_sales_configuration', args=['canais'])
        self.taxes = reverse('agro_sales_configuration', args=['impostos'])
        self.today = timezone.localdate()
        self.channel_data = dict(sales_company='2', name=self.channel.name, active='on')
        self.tax_data = dict(sales_company='2', name=self.rule.name, base='PRODUCTS', rate='4',
                             starts_on=self.today - timedelta(days=2), active='on')

    def select(self, value):
        session = self.client.session
        session['company_selection'] = value
        session.save()

    def test_channel_is_independent_and_has_no_payee_selector(self):
        self.assertContains(self.client.get(reverse('company_context')), self.channels)
        self.assertNotContains(self.client.get(self.channels), 'commission_payee')
        self.assertRedirects(self.client.post(self.channels, self.channel_data), self.channels)
        channel = SalesChannel.objects.get(company_id=2)
        self.assertEqual([row.pk for row in self.client.get(self.channels).context['page']], [channel.pk])
        edit = reverse('agro_sales_configuration_edit', args=['canais', channel.pk])
        self.assertRedirects(self.client.post(edit, {'sales_company': '2', 'name': 'Loja Agro'}), self.channels)
        channel.refresh_from_db()
        self.assertFalse(channel.active)
        self.channel.refresh_from_db()
        self.assertTrue(self.channel.active)
        self.assertEqual(self.channel.name, self.channel_data['name'])
        self.assertTrue(AuditLog.objects.filter(operation='sales_configuration', after__company_id=2).exists())

    def test_future_rate_and_foreign_identifiers(self):
        self.assertRedirects(self.client.post(self.taxes, self.tax_data), self.taxes)
        rule = TaxRule.objects.get(company_id=2)
        change = reverse('agro_tax_change', args=[rule.pk])
        tomorrow = self.today + timedelta(days=1)
        data = dict(sales_company='2', effective_from=tomorrow, rate='7', base='REVENUE',
                    reason='Revisão futura', revision=0)
        self.assertRedirects(self.client.post(change, data), change)
        self.assertEqual(effective_terms(rule, self.today)[0], Decimal('4'))
        self.assertEqual(effective_terms(rule, tomorrow)[0], Decimal('7'))
        self.assertEqual(effective_terms(self.rule, tomorrow)[0], Decimal('5'))
        self.assertContains(self.client.get(self.taxes), '4%')
        for url in (reverse('agro_tax_change', args=[self.rule.pk]),
                    reverse('agro_sales_configuration_edit', args=['impostos', self.rule.pk]),
                    reverse('agro_sales_configuration_edit', args=['canais', self.channel.pk])):
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, data).status_code, 404)

    def test_explicit_grants_and_retroactive_permission(self):
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, rules={'core.manage_taxes': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(self.channels).status_code, 403)
        self.assertRedirects(self.client.post(self.taxes, self.tax_data), self.taxes)
        rule = TaxRule.objects.get(company_id=2)
        url = reverse('agro_tax_change', args=[rule.pk])
        data = dict(sales_company='2', rate='7', effective_from=self.today - timedelta(days=1),
                    base='REVENUE', reason='Revisão anterior', revision=0)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertFalse(rule.changes.exists())

    def test_reject_stale_group_and_duplicate_marker(self):
        for marker in ('1', '', ['2', '2']):
            self.assertEqual(self.client.post(self.channels, dict(self.channel_data, sales_company=marker)).status_code, 409)
        for selection in ('group', '1'):
            self.select(selection)
            self.assertEqual(self.client.post(self.channels, self.channel_data).status_code, 403)
        self.assertFalse(SalesChannel.objects.filter(company_id=2).exists())

    def test_service_requires_scope_and_rejects_payee(self):
        with self.assertRaises(PermissionDenied):
            save_configuration(actor=self.actor, company_id=2, model=SalesChannel, data={'name': 'Loja'})
        self.actor._mvet_company_scope = CompanyScope((2,))
        with self.assertRaises(ValidationError):
            save_configuration(actor=self.actor, company_id=2, model=SalesChannel, data={'commission_payee': None})

    @override_settings(COMPANY_CONTEXT_ENABLED=False)
    def test_disabled(self):
        self.assertEqual(self.client.get(self.channels).status_code, 404)
        self.assertEqual(self.client.post(self.taxes, self.tax_data).status_code, 404)
