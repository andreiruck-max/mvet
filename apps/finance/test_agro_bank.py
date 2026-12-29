from uuid import uuid4
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.reporting.selectors import dre
from . import selectors
from .models import FinancialAccount, FinancialEntry, FinancialOperation, FinancialTitle
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroBank(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'active':True, 'cnpj':'12345678000299',
                                                       'cutover_date':self.cutoff})
        self.source, self.target = [FinancialAccount.objects.create(company_id=2, name=name,
            opening_balance=100, kind='BANK', opening_date=self.cutoff) for name in ('Origem', 'Destino')]
        self.client.force_login(self.admin)
        self.client.post(reverse('company_context'), {'company':'2'})
        self.url = reverse('agro_bank_transfers')
        self.data = dict(company='2', key=uuid4(), date=self.today, amount=40,
                         source=self.source.pk, destination=self.target.pk)
        self.period = dict(start=self.today, end=self.today)

    def action(self, op, name):
        url = reverse('agro_bank_action', args=[op.pk, name])
        return self.client.post(url, dict(company='2', date=self.today, reason='Correção'))

    def cash(self, account=None):
        return selectors.cash_summary(self.today, self.today, account, company_id=2)

    def test_planned_post_replay_and_reversal(self):
        for _ in range(2):
            self.assertRedirects(self.client.post(self.url, dict(self.data, planned='on')), self.url)
        op = FinancialOperation.objects.get()
        self.assertEqual(self.cash(self.source.pk)['actual'], 100)
        self.assertEqual(self.cash(self.source.pk)['projected'], 60)
        self.assertEqual(self.cash()['projected'], 200)
        statement = self.client.get(reverse('agro_statement',args=[self.source.pk]))
        self.assertEqual(statement.context['page'].paginator.count, 0)
        for _ in range(2):
            self.assertRedirects(self.action(op,'post'), self.url)
        self.action(op,'cancel')
        self.assertEqual(self.cash(self.source.pk)['actual'], 60)
        self.assertEqual(self.cash(self.target.pk)['actual'], 140)
        self.assertEqual(FinancialEntry.objects.count(), 2)
        for _ in range(2):
            self.assertRedirects(self.action(op,'reverse'), self.url)
        self.assertEqual(self.cash(self.source.pk)['actual'], 100)
        self.assertEqual(self.cash(self.target.pk)['actual'], 100)
        self.assertEqual(FinancialEntry.objects.filter(company_id=2).count(), 4)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(dre(self.period,company_id=2)['result'], 0)
        self.assertContains(self.client.get(reverse('agro_statement',args=[self.source.pk])), self.url)
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')

    def test_cancel_and_actual(self):
        self.client.post(self.url,dict(self.data, planned='on'))
        op = FinancialOperation.objects.get()
        self.assertRedirects(self.action(op,'cancel'), self.url)
        self.action(op,'post')
        self.assertEqual(self.cash(self.target.pk)['projected'], 100)
        self.assertRedirects(self.client.post(self.url,dict(self.data,key=uuid4())), self.url)
        self.assertEqual(self.cash(self.target.pk)['actual'], 140)
        self.assertEqual(self.cash()['actual'], 200)

    def test_boundaries(self):
        for pk in (self.source.pk, self.a.pk):
            self.assertEqual(self.client.post(self.url,dict(self.data,destination=pk)).status_code,200)
        self.assertEqual(self.client.post(self.url,dict(self.data,company='1')).status_code,409)
        UserCompanyAccess.objects.create(user=self.operator,company_id=2,active=True,rules={'core.view_finance':True})
        self.client.force_login(self.operator)
        self.client.post(reverse('company_context'), {'company':'2'})
        self.assertEqual(self.client.post(self.url,self.data).status_code,403)
        self.assertFalse(FinancialOperation.objects.exists())
        self.client.force_login(self.admin)
        self.client.post(reverse('company_context'), {'company':'group'})
        self.assertEqual(self.client.get(self.url).status_code,403)

    def test_withdrawal_and_reversal(self):
        self.settle(self.title(category='WITHDRAWAL',counterparty='Outro titular'))
        self.client.post(reverse('agro_title_new'),dict(company='2',key=uuid4(),direction='PAY',
            date=self.today,due_date=self.today,category='WITHDRAWAL',amount=90,
            description='Distribuição',counterparty='Sócio Agro',account=self.source.pk))
        title=FinancialTitle.objects.get(company_id=2)
        self.client.post(reverse('agro_payment',args=[title.pk]),dict(company='2',action='pay',
                         revision=0,account=self.source.pk))
        url=reverse('agro_withdrawals')
        page=self.client.get(url)
        self.assertEqual(page.context['result']['people'],[('Sócio Agro',90)])
        self.assertNotContains(page,'Outro titular')
        self.assertEqual(dre(self.period,company_id=2)['result'],0)
        self.assertIn('account',self.client.get(url,{'account':self.a.pk}).context['form'].errors)
        self.client.post(reverse('agro_payment_reverse',args=[title.pk,title.operations.get().pk]),
                         dict(company='2',date=self.today,reason='Correção'))
        result=self.client.get(url).context['result']
        self.assertEqual((result['outgoing'],result['incoming'],result['net']),(90,90,0))

    def test_disable_requires_resolving_pending_transfer(self):
        self.client.post(self.url,dict(self.data, planned='on'))
        op = FinancialOperation.objects.get()
        edit = reverse('agro_account_edit',args=[self.source.pk])
        payload = dict(name=self.source.name,kind='BANK',opening_balance=100,opening_date=self.cutoff)
        self.assertContains(self.client.post(edit,payload),'Confirme ou cancele')
        self.source.refresh_from_db()
        self.assertTrue(self.source.active)
        self.action(op,'cancel')
        self.assertEqual(self.client.post(edit,payload).status_code,302)
        self.source.refresh_from_db()
        self.assertFalse(self.source.active)
