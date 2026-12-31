from uuid import uuid4

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.finance.models import FinancialEntry
from apps.finance.test_agro_parity import BankFixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class FinancialSources(BankFixture, TestCase):
    def test_income_interest_and_reversal_are_scoped(self):
        self.title(date=self.today, category='FINANCIAL', description='Outra empresa')
        self.new_title(category='FINANCIAL', direction='RECEIVE', amount='12', description='Receita financeira')
        title = self.new_title(category='FINANCIAL')
        settlement = dict(company='2', key=uuid4(), date=self.today, revision=title.revision,
                          account=self.bank.pk, principal=30, interest=5, discount=0, actual=35, notes='Juros')
        self.assertEqual(self.client.post(reverse('agro_payment', args=[title.pk]), settlement).status_code, 302)
        op = FinancialEntry.objects.get().operation_id
        page = self.client.get(reverse('agro_dre'), self.period)
        result = page.context['lines'][-1]
        self.assertEqual(result['value'], 12-80-5)
        detail = self.client.get(result['url'])
        self.assertEqual(detail.context['total'], result['value'])
        self.assertNotContains(detail, 'Outra empresa')
        self.assertContains(detail, reverse('agro_payment', args=[title.pk]))
        self.assertContains(detail, reverse('agro_operation', args=[op]))
        for row in detail.context['page']:
            self.assertEqual(self.client.get(row['url']).status_code, 200)
        self.client.post(reverse('agro_payment_reverse', args=[title.pk, op]),
                         dict(company='2', date=self.today, reason='Corrigir liquidação'))
        detail = self.client.get(result['url'])
        self.assertEqual(detail.context['total'], 12-80)
        self.assertContains(detail, 'Estorno de juros')
        self.assertEqual(len(detail.context['page']), 4)
