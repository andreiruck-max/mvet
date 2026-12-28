from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.models import Company
from . import intake, services
from .models import RecurrenceRule
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class PreferencesTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'name': 'MVet Agro', 'cnpj': '11222333000181'})
        from apps.accounts.models import UserCompanyAccess
        UserCompanyAccess.objects.update_or_create(user=self.worker, company_id=1,
                                                 defaults={'active': True, 'inherit_legacy': True})
        self.client.force_login(self.master)
        self.select('2')

    def select(self, company):
        session = self.client.session
        session['company_selection'] = company
        session.save()

    def test_intake_is_independent_and_stale_tab_rejected(self):
        primary = intake.settings()
        self.contact()
        page = self.client.get(reverse('crm_intake'))
        self.assertContains(page, 'MVet Agro')
        self.assertTrue(page.context['config'].paused)
        self.assertEqual(page.context['waiting'], 0)
        data = dict(crm_company='2', starts_on=self.today, revision=0, daily_limit=11)
        self.assertEqual(self.client.post(reverse('crm_intake'), data).status_code, 302)
        self.assertEqual(intake.settings(2).daily_limit, 11)
        self.select('1')
        self.assertEqual(self.client.post(reverse('crm_intake'), data).status_code, 409)
        self.assertEqual(intake.settings().revision, primary.revision)
        self.assertEqual(intake.settings().daily_limit, primary.daily_limit)

    def test_rules_and_forged_ids(self):
        primary = RecurrenceRule.objects.filter(owning_company_id=1)
        primary.filter(result='NO_REPLY').update(days=41)
        page = self.client.get(reverse('crm_rules'))
        self.assertContains(page, 'MVet Agro')
        rules = page.context['formset'].queryset
        self.assertEqual(set(rules.values_list('owning_company_id', flat=True)), {2})
        self.assertEqual(rules.get(result='NO_REPLY').days, 7)
        rows = list(rules.values('id', 'days', 'allow_manual'))
        rows[0]['days'] = 23
        services.save_rules(actor=self.master, company_id=2, rows=rows)
        self.assertEqual(rules.get(pk=rows[0]['id']).days, 23)
        rows[0]['id'] = primary.first().pk
        with self.assertRaises(ValidationError):
            services.save_rules(actor=self.master, company_id=2, rows=rows)
        self.record(self.contact())
        self.assertEqual(primary.get(result='NO_REPLY').days, 41)

    def test_group_inactive_and_worker_denied(self):
        self.select('group')
        self.assertEqual(self.client.get(reverse('crm_rules')).status_code, 403)
        self.select('2')
        self.assertEqual(self.client.get(reverse('crm_queue')).status_code, 403)
        with self.assertRaises(PermissionDenied):
            services.settings_rules(self.worker, 2)
        Company.objects.filter(pk=2).update(active=False)
        self.assertEqual(self.client.get(reverse('crm_intake')).status_code, 403)
