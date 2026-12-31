from datetime import timedelta
from uuid import uuid4
from django.test import TestCase, override_settings
from django.urls import reverse
from django.db import transaction, IntegrityError
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.reporting.selectors import dre
from .models import FinancialTitle, FinancialEntry, FinancialAccount
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroTitles(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'active':True, 'cnpj':'12345678000299',
                                                       'cutover_date': self.cutoff})
        self.bank = FinancialAccount.objects.create(company_id=2, name='Banco Agro', kind='BANK',
                                                    opening_date=self.cutoff, opening_balance=1000)
        self.client.force_login(self.admin)
        self.client.post(reverse('company_context'), {'company':'2'})
        self.new = reverse('agro_title_new')
        self.data = dict(company='2', direction='PAY', description='Parcela Agro', date=self.today,
                         due_date=self.today, amount='100', category='LOAN_PRINCIPAL', account=self.bank.pk)
        self.period = dict(start=self.today, end=self.today)

    def create(self, **changes):
        data = dict(self.data, key=uuid4(), **changes)
        for _ in range(2):
            response = self.client.post(self.new, data)
            self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        title = FinancialTitle.objects.get(company_id=2, key=data['key'])
        self.detail = reverse('agro_payment', args=[title.pk])
        self.assertRedirects(response, self.detail)
        return title

    def test_loan_partial_interest_reversal_cancel(self):
        title = self.create()
        self.assertContains(self.client.get(reverse('agro_titles')), self.detail)
        self.assertContains(self.client.get(reverse('company_payables')), self.detail)
        self.assertFalse(FinancialEntry.objects.exists())
        post = dict(company='2', key=uuid4(), revision=0, date=self.today, account=self.bank.pk,
                    principal=40, actual=43, interest=3, discount=0, notes='Juros')
        for _ in range(2):
            self.assertRedirects(self.client.post(self.detail, post), self.detail)
        self.assertEqual(FinancialEntry.objects.get().amount, -43)
        self.assertEqual(dre(self.period, company_id=2)['result'], -3)
        self.assertEqual(dre(self.period)['result'], 0)
        cancel = reverse('agro_title_cancel', args=[title.pk])
        self.client.post(cancel, dict(company='2', revision=1, reason='Com baixa'))
        title.refresh_from_db()
        self.assertEqual((title.status, title.remaining), ('OPEN', 60))
        self.client.post(reverse('agro_payment_reverse', args=[title.pk, title.operations.get().pk]),
                         dict(company='2', date=self.today, reason='Correção'))
        self.assertEqual(dre(self.period, company_id=2)['result'], 0)
        self.assertEqual(self.client.post(cancel, dict(company='2', revision=1, reason='Antigo')).status_code, 409)
        self.client.post(cancel, dict(company='2', revision=2, reason='Sem efeito'))
        title.refresh_from_db()
        self.assertEqual(title.status, 'CANCELLED')
        self.assertEqual(sum(row.amount for row in FinancialEntry.objects.all()), 0)

    def test_capital_receipt_and_reclassification(self):
        title = self.create(direction='RECEIVE', category='OTHER')
        self.assertNotContains(self.client.get(self.detail), 'Pagar no vencimento')
        edit = reverse('agro_title_edit', args=[title.pk])
        data = dict(self.data, direction='RECEIVE', reason='Aporte', category='CAPITAL_INJECTION', revision=0)
        self.assertRedirects(self.client.post(edit, data), self.detail)
        self.assertEqual(title.edits.get().company_id, 2)
        self.assertEqual(self.client.post(edit, data).status_code, 200)
        self.assertRedirects(self.client.post(self.detail, dict(company='2', key=uuid4(), revision=1,
            date=self.today, account=self.bank.pk, principal=100, actual=100, interest=0, discount=0)), self.detail)
        self.assertEqual(FinancialEntry.objects.get().amount, 100)
        self.assertEqual(dre(self.period, company_id=2)['result'], 0)

    def test_lifecycle_boundaries(self):
        for change in [dict(category='OPERATING'), dict(category='OPENING'), dict(account=self.a.pk)]:
            self.assertEqual(self.client.post(self.new, {**self.data, 'key':uuid4(), **change}).status_code, 200)
        self.assertFalse(FinancialTitle.objects.exists())
        title = self.create(category='OPENING', opening='on', date=self.cutoff-timedelta(days=1))
        self.assertRedirects(self.client.post(self.detail, dict(company='2', revision=0,
                             action='pay', account=self.bank.pk)), self.detail)
        self.assertEqual(FinancialEntry.objects.get().amount, -100)
        self.assertEqual(dre(self.period, company_id=2)['result'], 0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            FinancialTitle.objects.filter(pk=title.pk).update(account=self.a)
        self.assertEqual(self.client.post(self.new, dict(self.data, company='1')).status_code, 409)
        self.assertEqual(self.client.get(reverse('agro_payment', args=[self.title().pk])).status_code, 404)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True, rules={'core.view_finance':True})
        self.client.force_login(self.operator)
        self.client.post(reverse('company_context'), {'company':'2'})
        self.assertEqual(self.client.get(self.new).status_code, 403)
        self.assertEqual(self.client.get(self.detail).status_code, 200)
        self.assertEqual(self.client.post(self.detail, {'company':'2'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('agro_title_edit', args=[title.pk])).status_code, 403)

    def test_classifications_recognize_only_financial_result(self):
        for category, _ in FinancialTitle.CATEGORIES:
            if category in ('OPERATING', 'OPENING', 'FINANCIAL', 'OTHER'):
                continue
            self.create(category=category)
        self.assertEqual(dre(self.period, company_id=2)['result'], 0)
        self.create(category='FINANCIAL', amount='12')
        self.create(category='FINANCIAL', direction='RECEIVE', amount='5')
        self.assertEqual(dre(self.period, company_id=2)['result'], -7)
        self.assertEqual(dre(self.period)['result'], 0)
        self.assertFalse(FinancialEntry.objects.exists())

    def test_duplicate_submit_wrong_scope_and_ledger_ownership(self):
        title = self.create()
        data = dict(company='2', key=uuid4(), revision=0, date=self.today, account=self.a.pk,
                    principal=100, actual=100, interest=0, discount=0)
        self.assertIn('account', self.client.post(self.detail, data).context['form'].errors)
        self.assertEqual(self.client.post(self.detail, dict(data, company=['2','2'])).status_code, 409)
        self.assertFalse(FinancialEntry.objects.exists())
        self.client.post(reverse('company_context'), {'company':'group'})
        self.assertEqual(self.client.get(self.new).status_code, 403)
        self.client.post(reverse('company_context'), {'company':'1'})
        self.assertEqual(self.client.get(self.detail).status_code, 403)
        self.assertEqual(self.client.get(reverse('financial_title', args=[title.pk])).status_code, 404)

    def test_independent_due_days_and_repeated_processing(self):
        from apps.notifications.services import refresh
        from apps.notifications.models import Notification
        title = self.create(due_date=self.today + timedelta(days=5))
        config = reverse('notification_configuration')
        params = {'alert_company':2, 'due':'on', 'due_days':4}
        self.assertEqual(self.client.post(config, params).status_code, 302)
        refresh()
        alerts = Notification.objects.filter(kind='DUE', company_id=2, entity_id=title.pk)
        self.assertFalse(alerts.exists())
        self.assertEqual(self.client.post(config, dict(params, due_days=5)).status_code, 302)
        refresh()
        refresh()
        self.assertEqual(alerts.get().revision, 1)
        result = self.client.get(reverse('notifications_api'), {'kind':'DUE'}).json()['results']
        self.assertEqual([(n['company_id'], n['url']) for n in result], [(2, self.detail)])
        self.assertEqual(self.client.get(self.detail).status_code, 200)
        self.assertFalse(FinancialEntry.objects.exists())
        self.assertEqual(FinancialTitle.objects.filter(company_id=2).count(), 1)

    def test_receivable_alert_links_to_manual_title(self):
        from apps.notifications.services import refresh
        title = self.create(direction='RECEIVE', category='FINANCIAL')
        refresh()
        api = reverse('notifications_api')
        result = self.client.get(api, {'kind':'DUE'}).json()
        self.assertEqual([row['url'] for row in result['results']], [self.detail])
        self.assertEqual(self.client.post(self.detail, dict(company='2', action='pay', revision=0,
                         account=self.bank.pk)).status_code, 403)
        self.assertFalse(title.operations.exists())
        self.client.post(reverse('agro_title_cancel', args=[title.pk]),
                         dict(company='2', revision=0, reason='Correção'))
        refresh()
        self.assertEqual(self.client.get(api, {'kind':'DUE'}).json()['count'], 0)
