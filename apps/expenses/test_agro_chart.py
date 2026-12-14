from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.core.models import Company
from apps.accounts.models import UserCompanyAccess
from .models import ChartOfAccount
from .tests import Fixture
from .forms import CategoryForm, RuleForm
from .chart import install_chart


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroChartTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'cnpj':'12345678000299', 'active':True})
        self.client.force_login(self.admin)
        self.client.post(reverse('company_context'), {'company':'2'})
        self.url = reverse('agro_chart')
        self.install = {'company':'2', 'action':'install'}

    def test_same_code_separate_chart_and_idempotent_setup(self):
        install_chart()
        primary = ChartOfAccount.objects.filter(company_id=1)
        before = list(primary.values())
        for _ in range(2):
            self.assertContains(self.client.post(self.url, self.install, follow=True), 'Embalagens')
        agro = ChartOfAccount.objects.get(company_id=2, code='02.06')
        self.assertEqual(agro.parent.company_id, 2)
        self.assertNotEqual(agro.pk, primary.get(code='02.06').pk)
        self.assertEqual(before, list(primary.values()))
        self.assertFalse(CategoryForm().fields['parent'].queryset.filter(company_id=2).exists())
        self.assertFalse(RuleForm().fields['category'].queryset.filter(company_id=2).exists())
        self.assertEqual(self.client.get(reverse('agro_chart_edit', args=[self.root.pk])).status_code, 404)
        self.client.post(reverse('company_context'), {'company':'1'})
        self.assertEqual(self.client.get(reverse('expense_category_edit',args=[agro.pk])).status_code, 404)
        self.assertEqual(self.client.post(self.url, self.install).status_code, 403)

    def test_parent_and_owner_guard(self):
        data = dict(company='2', code='04', name='Grupo Agro', nature='OPERATING', active='on')
        self.assertRedirects(self.client.post(self.url, data), self.url)
        root = ChartOfAccount.objects.get(company_id=2)
        data.update(code='04.01', name='Local', parent=self.root.pk, postable='on')
        self.client.post(self.url, data)
        self.assertEqual(ChartOfAccount.objects.filter(company_id=2).count(), 1)
        self.assertRedirects(self.client.post(self.url, dict(data,parent=root.pk)), self.url)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ChartOfAccount.objects.filter(pk=root.pk).update(parent_id=self.root.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ChartOfAccount.objects.filter(pk=root.pk).update(company_id=1, code='88')

    def test_requires_configuration_grant_and_current_context(self):
        self.assertEqual(self.client.post(self.url, {'action':'install'}).status_code, 409)
        UserCompanyAccess.objects.create(user=self.operator,company_id=2,rules={'core.operate_expenses':True})
        self.client.force_login(self.operator)
        self.client.post(reverse('company_context'), {'company':'2'})
        self.assertEqual(self.client.post(self.url,self.install).status_code, 403)
        self.assertFalse(ChartOfAccount.objects.filter(company_id=2).exists())
