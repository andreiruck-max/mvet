from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from django.contrib.auth.models import User
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.accounts.company_context import CompanyScope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import AuditLog, Company
from apps.reporting.selectors import dre
from . import services
from .models import FinancialAccount, FinancialEntry, FinancialTitle
from .tests import Fixture


class BankFixture(Fixture):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults=dict(active=True, cnpj='12345678000299',
                                                            cutover_date=self.cutoff))
        self.bank = FinancialAccount.objects.create(company_id=2, name='Conta Agro', kind='BANK',
            opening_date=self.cutoff, opening_balance=200)
        self.client.force_login(self.admin)
        self.client.post(reverse('company_context'), {'company':'2'})
        self.entry = reverse('agro_account_entry', args=[self.bank.pk])
        self.delete = reverse('agro_account_delete', args=[self.bank.pk])
        self.statement = reverse('agro_statement', args=[self.bank.pk])
        self.day = reverse('agro_day', args=[self.bank.pk, self.today])
        self.data = dict(company='2', key=uuid4(), date=self.today, description='Reembolso teste',
                         direction='RECEIVE', amount=Decimal('80'), category='REIMBURSEMENT')
        self.period = dict(start=self.today, end=self.today)

    def new_title(self, **changes):
        data = dict(self.data, key=uuid4(), due_date=self.today, direction='PAY',
                    description='Pagamento Agro', account=self.bank.pk)
        data.update(changes)
        self.assertEqual(self.client.post(reverse('agro_title_new'), data).status_code, 302)
        return FinancialTitle.objects.get(key=data['key'])


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroParity(BankFixture, TestCase):
    def test_entry_statement_replay_and_reversal(self):
        self.assertTrue(self.client.get(self.entry, {'_modal':'1'}).context['modal_mode'])
        for _ in range(2):
            self.assertRedirects(self.client.post(self.entry, self.data), self.statement)
        entry = FinancialEntry.objects.get()
        title = entry.operation.title
        self.assertEqual((entry.amount, title.company_id, title.remaining), (80, 2, 0))
        detail = reverse('agro_operation', args=[entry.operation_id])
        self.assertContains(self.client.get(self.day), detail)
        self.assertContains(self.client.get(detail), reverse('agro_payment', args=[title.pk]))
        self.assertEqual(self.client.get(self.statement).context['closing'], 280)
        self.assertEqual(dre(self.period, company_id=2)['result'], 0)
        self.assertEqual(self.client.get(self.statement, {'category':'FINANCIAL'}).context['closing'], 280)
        self.assertEqual(len(self.client.get(self.statement, {'category':'FINANCIAL'}).context['page']), 0)
        undo = reverse('agro_payment_reverse', args=[title.pk, entry.operation_id])
        self.client.post(undo, dict(company='2', date=self.today, reason='Correção'))
        title.refresh_from_db()
        self.assertEqual(title.status, 'CANCELLED')
        self.assertEqual(self.client.get(self.statement).context['closing'], 200)
        self.assertEqual(self.client.get(reverse('agro_cash_flow'), {'mode':'projected'}).context['closing'], 200)
        self.assertEqual(FinancialEntry.objects.count(), 2)

    def test_delete_unused_only(self):
        self.assertEqual(self.client.get(self.delete).status_code, 405)
        self.assertEqual(self.client.post(self.delete, {'company':'1'}).status_code, 409)
        self.assertEqual(self.client.post(reverse('agro_account_delete', args=[self.a.pk]),
                                          {'company':'2'}).status_code, 404)
        self.assertRedirects(self.client.post(self.delete, {'company':'2'}), reverse('agro_accounts'))
        self.assertTrue(AuditLog.objects.filter(operation='delete_unused_account', entity_id=self.bank.pk).exists())
        self.assertFalse(FinancialAccount.objects.filter(pk=self.bank.pk).exists())
        self.assertTrue(FinancialAccount.objects.filter(pk=self.a.pk).exists())

    def test_schedule_partial_forecast_and_api(self):
        title = self.new_title()
        self.new_title(account='', amount=33)
        schedule = reverse('agro_schedule', args=[title.pk])
        detail = reverse('agro_payment', args=[title.pk])
        tomorrow = self.today + timedelta(days=1)
        forecast = dict(company='2', due_date=tomorrow, account=self.bank.pk, revision=0, notes='Adiado')
        self.assertContains(self.client.get(schedule), self.bank.name)
        self.assertEqual(self.client.post(schedule, dict(forecast, company=['2','1'])).status_code, 409)
        self.assertEqual(self.client.post(schedule, dict(forecast, account=self.a.pk)).status_code, 200)
        self.assertRedirects(self.client.post(schedule, forecast), detail)
        self.assertContains(self.client.post(schedule, forecast), 'Título mudou')
        self.assertContains(self.client.get(detail), 'Adiado')
        self.assertFalse(FinancialEntry.objects.exists())
        payment = dict(company='2', key=uuid4(), date=self.today, revision=1, account=self.bank.pk,
                       principal=30, interest=5, discount=2, actual=33, notes='Multa e desconto')
        self.assertRedirects(self.client.post(detail, payment), detail)
        api = reverse('cash_api')
        params = dict(account=self.bank.pk, start=self.today, end=tomorrow)
        day = reverse('agro_day', args=[self.bank.pk, tomorrow])
        self.assertNotContains(self.client.get(day), title.description)
        self.assertContains(self.client.get(day, {'mode':'projected'}), title.description)
        self.assertEqual(self.client.get(api, dict(params, account=self.a.pk)).status_code, 400)
        self.assertEqual(Decimal(self.client.get(api, params).json()['days'][-1]['projected']), 167)
        params['mode'] = 'projected'
        result = self.client.get(api, params).json()
        self.assertEqual(Decimal(result['unallocated']['pay']), 0)
        self.assertEqual(Decimal(result['days'][-1]['projected']), 117)
        cash = self.client.get(reverse('agro_cash_flow'), params)
        self.assertContains(cash, day)
        self.assertEqual(cash.context['closing'], 117)
        self.client.post(self.delete, {'company':'2'})
        self.assertTrue(FinancialAccount.objects.filter(pk=self.bank.pk).exists())
        self.assertEqual(self.client.post(reverse('agro_title_cancel', args=[title.pk]),
            dict(company='2', revision=2, reason='Ainda liquidado')).status_code, 302)
        title.refresh_from_db()
        self.assertEqual((title.status, title.remaining), ('OPEN', 50))

    def test_classification_history_and_files(self):
        self.settle(self.title(description='Outro CNPJ', category='ACCOUNTING_ADJUST'))
        self.assertRedirects(self.client.post(self.entry, self.data), self.statement)
        title = FinancialTitle.objects.get(company_id=2)
        url = reverse('agro_reclassify', args=[title.pk])
        before = list(FinancialEntry.objects.values())
        data = dict(company='2', category='ACCOUNTING_ADJUST', revision=title.revision, reason='Revisão de saldo')
        self.assertNotContains(self.client.get(url), 'value="OPERATING"')
        self.assertEqual(self.client.post(url, dict(data, category='OPERATING')).status_code, 400)
        self.assertEqual(self.client.post(url, dict(data, company='1')).status_code, 409)
        response = self.client.post(url, data, follow=True)
        self.assertContains(response, 'Revisão de saldo')
        self.assertContains(response, 'REIMBURSEMENT → ACCOUNTING_ADJUST')
        self.assertEqual(self.client.post(url, data).status_code, 400)
        self.assertEqual(before, list(FinancialEntry.objects.values()))
        self.assertEqual(title.edits.count(), 1)
        filters = dict(self.period, category='all_classified')
        cash, titles = reverse('agro_cash_flow'), reverse('agro_titles')
        totals = self.client.get(cash, filters).context['totals']
        self.assertEqual((totals['received'], totals['paid']), (80, 0))
        row, = self.client.get(reverse('cash_api'), filters).json()['classified_days']
        self.assertEqual((row['category'], Decimal(row['received'])), ('ACCOUNTING_ADJUST', 80))
        for url, params in [(cash, filters), (cash, self.period), (titles, {'status':'paid'})]:
            response = self.client.get(url, dict(params, export='xlsx'))
            with ZipFile(BytesIO(response.content)) as book:
                page = book.read('xl/worksheets/sheet1.xml')
                self.assertIn(b'12345678000299', page)
                self.assertIn(b'<v>80', page)
                self.assertNotIn(b'Outro CNPJ', page)
                self.assertIn(b'FF14532D', book.read('xl/styles.xml'))
            self.assertTrue(self.client.get(url, dict(params, export='pdf')).content.startswith(b'%PDF'))

    def test_scopes_and_viewer(self):
        self.assertEqual(self.client.post(self.entry, dict(self.data, company='1')).status_code, 409)
        self.assertEqual(self.client.post(reverse('agro_account_entry', args=[self.a.pk]), self.data).status_code, 404)
        title = self.new_title()
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True, rules={'core.view_finance':True})
        self.client.force_login(self.operator)
        self.client.post(reverse('company_context'), {'company':'2'})
        for url in (self.entry, self.delete, reverse('agro_schedule', args=[title.pk]),
                    reverse('agro_reclassify', args=[title.pk])):
            self.assertEqual(self.client.post(url, self.data).status_code, 403)
        self.assertEqual(self.client.get(reverse('agro_titles'), {'export':'xlsx'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('cash_api')).status_code, 200)
        self.client.force_login(self.admin)
        self.client.post(reverse('company_context'), {'company':'group'})
        for url in (self.entry, self.day, self.statement, reverse('cash_api')):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertFalse(FinancialEntry.objects.exists())


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class ConcurrentAgroEntries(BankFixture, TransactionTestCase):
    def test_same_entry_two_sessions(self):
        def submit(_):
            close_old_connections()
            try:
                user = User.objects.get(pk=self.admin.pk)
                user._mvet_company_scope = CompanyScope((2,))
                return services.account_entry(actor=user, account_id=self.bank.pk, company_id=2,
                    **{k:v for k,v in self.data.items() if k != 'company'}).pk
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(len(set(pool.map(submit, range(2)))), 1)
        self.assertEqual(FinancialEntry.objects.get().amount, 80)
        self.assertEqual(FinancialTitle.objects.get().settled, 80)
