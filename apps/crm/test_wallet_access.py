from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from . import services, selectors, intake
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class WalletAccessTests(Fixture, TestCase):
    def grant(self, user, company, allowed, inherit=False):
        return UserCompanyAccess.objects.update_or_create(
            user=user, company_id=company,
            defaults=dict(active=True, inherit_legacy=inherit, rules={'core.operate_crm': allowed}),
        )[0]

    def test_revocation_blocks_wallet_and_daily_assignment(self):
        grant = self.grant(self.worker, 1, False, inherit=True)
        contact = self.contact()
        intake.configure(actor=self.master, daily_limit=2, paused=False,
                         starts_on=self.today, revision=intake.settings().revision)
        grant.inherit_legacy = False
        grant.save()
        self.client.force_login(self.worker)
        self.assertEqual(self.client.get(reverse('crm_queue')).status_code, 403)
        with self.assertRaises(PermissionDenied):
            self.record(contact)
        with self.assertRaises(ValidationError):
            services.validate_owner(self.worker)
        self.assertEqual(intake.release_today(actor=self.master), 0)
        self.assertTrue(selectors.contacts(self.master).filter(pk=contact.pk).exists())

    def test_explicit_grant_without_global_permission(self):
        self.worker.user_permissions.clear()
        self.grant(self.worker, 1, True)
        self.grant(self.other, 1, True)
        contact = self.contact()
        self.assertFalse(selectors.contacts(self.other).filter(pk=contact.pk).exists())
        self.client.force_login(self.worker)
        self.assertContains(self.client.get(reverse('crm_contacts')), contact.name)
        self.assertTrue(services.owners().filter(pk=self.worker.pk).exists())

    def test_agro_grant_does_not_enable_primary_or_agro_routes(self):
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '11222333000181'})
        grant = self.grant(self.worker, 2, True)
        self.grant(self.worker, 1, False)
        self.assertTrue(services.owners(2).filter(pk=self.worker.pk).exists())
        self.assertFalse(services.owners().filter(pk=self.worker.pk).exists())
        with self.assertRaises(PermissionDenied):
            self.contact()
        grant.active = False
        grant.save()
        self.assertFalse(services.owners(2).filter(pk=self.worker.pk).exists())

    def test_filters_keep_history_but_hide_unrelated_users(self):
        from .forms import ActivityReportForm
        grant = self.grant(self.worker, 1, True)
        self.record(self.contact())
        grant.active = False
        grant.save()
        form = ActivityReportForm(actor=self.master)
        for field in ('owner', 'performed_by'):
            choices = form.fields[field].queryset
            self.assertTrue(choices.filter(pk=self.worker.pk).exists())
            self.assertFalse(choices.filter(pk=self.other.pk).exists())
