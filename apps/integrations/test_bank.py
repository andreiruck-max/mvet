from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch
from django.contrib.auth.models import User, Permission
from django.core.exceptions import ValidationError, PermissionDenied
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from apps.core.models import Company
from apps.finance.models import FinancialAccount, FinancialEntry, FinancialOperation, FinancialTitle
from apps.inventory.models import StockMovement
from .models import BlingConnection, BlingBankAccount, BlingBankLink, BlingBankRun, BlingBankEntry, BlingBankDay
from . import bank_services as svc


@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class BankTests(TestCase):
    def setUp(self):
        Company.objects.get_or_create(pk=1)
        self.actor=User.objects.create_superuser('bank-owner')
        self.today=timezone.localdate(); self.start=self.today-timedelta(days=2)
        self.conn=BlingConnection.objects.create(pk=1,issuer='12345678000195',tokens='synthetic')
        self.account=FinancialAccount.objects.create(name='Carteira teste',kind='WALLET',opening_date=self.start,opening_balance=D('100'))
        self.external=BlingBankAccount.objects.create(connection=self.conn,external_id='12',description='Carteira externa')
        self.link=svc.configure(actor=self.actor,account_id=self.account.pk,external=self.external,start_date=self.start,opening_balance=D('100'),automatic=True)

    def row(self, id='1', **changes):
        return dict(dict(id=id,contaFinanceira={'id':12},data=str(self.today),debCred='C',situacao='R',valor='1200.00',descricao='Liberações'),**changes)

    def queue(self,start=None,end=None):
        return svc.enqueue(actor=self.actor,link_id=self.link.pk,start=start or self.start,end=end or self.today)

    def page(self,run,data):
        run.refresh_from_db()
        with patch('apps.integrations.bling.read', return_value={'data':data}) as read:
            svc.process_page(run)
        run.refresh_from_db()
        return read

    def complete(self,run,data):
        self.page(run,data); self.page(run,[]); self.page(run,[])
        self.assertEqual(run.status,'DONE')

    def test_atomic_pagination_idempotence_and_net_many_to_one(self):
        other=FinancialAccount.objects.create(name='Origem sintética',kind='BANK',opening_date=self.start)
        operation=FinancialOperation.objects.create(actor=self.actor,date=self.today,kind='TRANSFER',status='POSTED',fingerprint='synthetic',description='Liberação consolidada',actual=1000)
        FinancialEntry.objects.create(operation=operation,account=other,amount=-1000)
        FinancialEntry.objects.create(operation=operation,account=self.account,amount=1000)
        run=self.queue()
        self.page(run,[self.row()])
        self.assertFalse(self.link.entries.exists())
        self.page(run,[self.row('2',debCred='D',valor='200')])
        self.page(run,[]); self.page(run,[])
        self.assertEqual(run.status,'DONE')
        c=svc.comparison(self.link,self.start,self.today)
        self.assertEqual(c['net_difference'],0);self.assertEqual(c['balance_difference'],0)
        self.assertEqual(c['remote_balance'],1100)
        self.assertEqual(self.link.entries.count(),2)
        self.assertEqual(FinancialEntry.objects.count(),2)
        self.assertEqual(FinancialTitle.objects.count(),0);self.assertEqual(StockMovement.objects.count(),0)
        second=self.queue();self.complete(second,[self.row(),self.row('2',debCred='D',valor='200')])
        self.assertEqual(self.link.entries.count(),2)

    def test_failure_preserves_previous_statement_and_retries(self):
        self.complete(self.queue(),[self.row()])
        run=self.queue();self.page(run,[self.row(valor='999')])
        with patch('apps.integrations.bling.read',side_effect=ValidationError('Falha temporária')):
            svc.process_page(run)
        run.refresh_from_db();self.assertEqual(run.page,2);self.assertEqual(run.status,'QUEUED')
        self.assertEqual(self.link.entries.get().amount,1200)
        self.assertGreater(run.next_attempt,timezone.now())
        self.page(run,[]);self.page(run,[])
        self.assertEqual(self.link.entries.get().amount,999)

    def test_excluded_missing_and_changed_rows_retained(self):
        self.complete(self.queue(),[self.row(),self.row('2')])
        run=self.queue();self.page(run,[])
        self.page(run,[self.row(situacao='E')]);self.page(run,[])
        self.assertTrue(self.link.entries.get(external_id='1').deleted)
        self.assertFalse(self.link.entries.get(external_id='2').present)
        self.assertEqual(self.link.entries.count(),2)
        self.assertEqual(svc.comparison(self.link,self.start,self.today)['remote_net'],0)

    def test_blank_situation_is_accepted_when_query_phase_matches(self):
        run = self.queue()
        self.page(run, [self.row(situacao='')])
        self.page(run, [])
        self.page(run, [])
        run.refresh_from_db()
        self.assertEqual(run.status, 'DONE')
        self.assertEqual(self.link.entries.count(), 1)
        self.assertFalse(self.link.entries.get().deleted)
        self.assertEqual(svc.comparison(self.link, self.start, self.today)['remote_net'], D('1200'))

    def test_blank_situation_in_excluded_phase_remains_excluded(self):
        run = self.queue()
        self.page(run, [])
        self.page(run, [self.row(situacao='')])
        self.page(run, [])
        run.refresh_from_db()
        self.assertEqual(run.status, 'DONE')
        entry = self.link.entries.get()
        self.assertTrue(entry.deleted)
        self.assertEqual(svc.comparison(self.link, self.start, self.today)['remote_net'], D('0'))

    def test_conflicting_blank_phase_response_is_not_published(self):
        run = self.queue()
        self.page(run, [self.row(situacao='')])
        self.page(run, [])
        self.page(run, [self.row(situacao='')])
        run.refresh_from_db()
        self.assertEqual(run.status, 'QUEUED')
        self.assertIn('registrado e excluído', run.message)
        self.assertEqual(self.link.entries.count(), 0)

    def test_no_false_zero_for_unknown_days_or_missing_opening(self):
        self.complete(self.queue(start=self.today),[self.row()])
        c=svc.comparison(self.link,self.start,self.today)
        self.assertIsNone(c['remote_net']);self.assertIsNone(c['remote_balance'])
        self.assertEqual(svc.comparison(self.link,self.today,self.today)['remote_net'],1200)
        self.link.opening_balance=None; self.link.save()
        self.assertIsNone(svc.comparison(self.link,self.today,self.today)['remote_balance'])

    def test_automatic_coalesces_requests_fills_gap_and_runs_on_each_visit(self):
        self.complete(self.queue(end=self.today-timedelta(days=1)),[])
        run=svc.enqueue(actor=self.actor,link_id=self.link.pk,automatic=True)
        self.assertEqual(run.start,self.today-timedelta(days=1));self.assertEqual(run.end,self.today)
        self.assertEqual(svc.enqueue(actor=self.actor,link_id=self.link.pk,automatic=True).pk,run.pk)
        self.complete(run,[])
        next_run=svc.enqueue(actor=self.actor,link_id=self.link.pk,automatic=True)
        self.assertEqual(next_run.start,self.today);self.assertNotEqual(next_run.pk,run.pk)
        self.link.automatic=False;self.link.save()
        self.assertIsNone(svc.enqueue(actor=self.actor,link_id=self.link.pk,automatic=True))

    def test_opening_during_historical_import_still_schedules_today(self):
        old=self.queue(end=self.start)
        self.assertEqual(svc.enqueue(actor=self.actor,link_id=self.link.pk,automatic=True).pk,old.pk)
        self.complete(old,[])
        follow=self.link.runs.get(status='QUEUED')
        self.assertEqual(follow.end,self.today)

    def test_invalid_wrong_account_precision_and_repeated_pages_never_publish(self):
        for changes in ({'contaFinanceira':{'id':99}},{'valor':'NaN'},{'valor':'1.001'},{'debCred':'?'},{'data':str(self.today+timedelta(days=1))}):
            run=self.queue();self.page(run,[self.row(**changes)])
            self.assertEqual(run.status,'QUEUED');self.assertFalse(self.link.entries.exists())
            run.status='FAILED';run.save()
        run=self.queue();self.page(run,[self.row()]);self.page(run,[self.row()])
        self.assertEqual(run.page,2);self.assertEqual(run.status,'QUEUED');self.assertFalse(self.link.entries.exists())

    def test_permissions_csrf_read_only_gets_and_revocation(self):
        user=User.objects.create_user('bank-no-access')
        self.client.force_login(user)
        for name in ['financial_account','bling_bank_statement','bling_bank_status','bling_bank_settings']:
            self.assertEqual(self.client.get(reverse(name,args=[self.account.pk])).status_code,403)
        with self.assertRaises(PermissionDenied):svc.enqueue(actor=user,link_id=self.link.pk,automatic=True)
        self.client.force_login(self.actor)
        with patch('apps.integrations.bling.read') as read:
            for name in ['financial_account','bling_bank_statement','bling_bank_status']:
                self.assertEqual(self.client.get(reverse(name,args=[self.account.pk])).status_code,200)
            read.assert_not_called()
        self.assertEqual(BlingBankRun.objects.count(),0)
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(self.actor)
        self.assertEqual(csrf.post(reverse('bling_bank_refresh',args=[self.account.pk]),{'mode':'automatic'}).status_code,403)
        self.assertEqual(self.client.post(reverse('bling_bank_refresh',args=[self.account.pk]),{'mode':'automatic'}).status_code,200)
        run=self.link.runs.get();self.actor.is_active=False;self.actor.save()
        with patch('apps.integrations.bling.read') as read:svc.tick();read.assert_not_called()
        run.refresh_from_db();self.assertEqual(run.status,'FAILED')

    def test_mapping_unique_and_catalog_paging(self):
        with patch('apps.integrations.bling.read',return_value={'data':[{'id':12,'descricao':'Nome atualizado'}]}) as read:
            self.assertTrue(svc.fetch_accounts(actor=self.actor,page=1))
        self.external.refresh_from_db();self.assertEqual(self.external.description,'Nome atualizado')
        self.assertIn('ocultarTipoContaBancaria=false',read.call_args.args[0])
        other=FinancialAccount.objects.create(name='Outra',kind='BANK',opening_date=self.start)
        with self.assertRaises(ValidationError):
            svc.configure(actor=self.actor,account_id=other.pk,external=self.external,start_date=self.start,opening_balance=0,automatic=True)

    def test_future_and_planned_local_movements_do_not_enter_comparison(self):
        other=FinancialAccount.objects.create(name='Outra origem',kind='BANK',opening_date=self.start)
        for status,day in [('PLANNED',self.today),('POSTED',self.today+timedelta(days=1))]:
            op=FinancialOperation.objects.create(actor=self.actor,date=day,kind='TRANSFER',status=status,fingerprint=status,description='Sintético',actual=50)
            FinancialEntry.objects.create(operation=op,account=self.account,amount=50)
            FinancialEntry.objects.create(operation=op,account=other,amount=-50)
        self.complete(self.queue(),[])
        self.assertEqual(svc.comparison(self.link,self.start,self.today)['local_balance'],100)

    def test_signed_debit_iso_datetime_and_float_representation(self):
        run=self.queue()
        self.complete(run,[self.row(debCred='D',valor=-13.000000000000002,data=str(self.today)+'T12:30:00-03:00')])
        self.assertEqual(self.link.entries.get().amount,D('-13'))
        run=self.queue();self.page(run,[self.row(contaFinanceira={'id':99})])
        self.assertIn('contaFinanceira.id',run.message)
        self.assertEqual(self.link.entries.get().amount,D('-13'))

    def test_badge_and_open_refresh_with_automatic_disabled(self):
        self.assertNotEqual(svc.balance_badge(self.account)['symbol'],'✓')
        self.link.automatic=False;self.link.save()
        self.client.force_login(self.actor)
        response=self.client.post(reverse('bling_bank_refresh',args=[self.account.pk]),{'mode':'open'})
        self.assertEqual(response.status_code,200)
        run=self.link.runs.get()
        run.status='DONE';run.finished_at=timezone.now();run.save()
        for offset in range(3): BlingBankDay.objects.create(link=self.link,date=self.start+timedelta(days=offset),checked_at=timezone.now())
        self.assertEqual(svc.balance_badge(self.account)['symbol'],'✓')
        self.account.opening_balance=D('101');self.account.save()
        self.assertEqual(svc.balance_badge(self.account)['symbol'],'≠')
        run.status='FAILED';run.save()
        self.assertNotEqual(svc.balance_badge(self.account)['symbol'],'✓')

    def test_statement_account_switch_preserves_period(self):
        self.client.force_login(self.actor)
        other=FinancialAccount.objects.create(name='Outra',kind='BANK',opening_date=self.start)
        response=self.client.get(reverse('bling_bank_statement',args=[self.account.pk]),{'account':other.pk,'period':'today'})
        self.assertEqual(response.status_code,302)
        self.assertIn(reverse('bling_bank_statement',args=[other.pk]),response.url)
        self.assertIn('period=today',response.url)
        response=self.client.get(reverse('bling_bank_statement',args=[self.account.pk]))
        self.assertContains(response,'data-open-refresh="1"')

    def agro_bank(self):
        Company.objects.update_or_create(pk=2, defaults={'active':True, 'cnpj':'12345678000299'})
        conn = BlingConnection.objects.create(pk=2, company_id=2, issuer='12345678000299', tokens='synthetic')
        bank = FinancialAccount.objects.create(company_id=2, name='Banco Agro', kind='BANK',
                                               opening_date=self.start, opening_balance=200)
        self.client.force_login(self.actor)
        self.client.post(reverse('company_context'), {'company':'2'})
        return conn, bank

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_same_external_id_separate_connections_and_no_financial_writes(self):
        conn, bank = self.agro_bank()
        url = reverse('bling_bank_settings', args=[bank.pk])
        statement = reverse('bling_bank_statement', args=[bank.pk])
        with patch('apps.integrations.bling.read', return_value={'data':[{'id':12,'descricao':'Bling Agro'}]}) as read:
            response = self.client.post(url, {'bling_company':'2', 'action':'catalog'})
            self.assertEqual(read.call_args.kwargs['company_id'], 2)
        self.assertContains(response, 'Bling Agro')
        self.assertNotContains(response, self.external.description)
        self.external.refresh_from_db()
        self.assertEqual(self.external.description, 'Carteira externa')
        external = BlingBankAccount.objects.get(connection=conn)
        values = dict(bling_company='2', action='save', external=self.external.pk, start_date=self.start,
                      opening_balance='200', automatic='on')
        self.assertIn('external', self.client.post(url, values).context['form'].errors)
        self.assertFalse(BlingBankLink.objects.filter(account=bank).exists())
        values['external'] = external.pk
        self.assertRedirects(self.client.post(url, values), statement)
        run = BlingBankRun.objects.get(link__account=bank)
        for page in [[self.row(valor='50')], [], []]:
            read = self.page(run, page)
            self.assertEqual(read.call_args.kwargs['company_id'], 2)
        self.assertEqual(run.status, 'DONE')
        self.assertFalse(self.link.entries.exists())
        result = svc.comparison(run.link, self.start, self.today)
        self.assertEqual((result['local_balance'], result['remote_balance'], result['balance_difference']),
                         (200, 250, -50))
        self.assertFalse(FinancialEntry.objects.exists())
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertNotContains(self.client.get(statement), self.account.name)
        self.assertContains(self.client.get(statement), reverse('agro_statement',args=[bank.pk]))
        self.assertEqual(self.client.get(statement, {'account':self.account.pk}).status_code,404)
        for name in ('bling_bank_statement','bling_bank_settings','bling_bank_status'):
            self.assertEqual(self.client.get(reverse(name,args=[self.account.pk])).status_code,404)
        self.client.post(reverse('company_context'), {'company':'1'})
        self.assertEqual(self.client.get(statement).status_code,404)
        self.assertNotContains(self.client.get(reverse('bling_bank_settings',args=[self.account.pk])), 'Bling Agro')
        self.assertEqual(self.client.post(url, values).status_code,409)
        self.client.post(reverse('company_context'), {'company':'group'})
        self.assertEqual(self.client.get(statement).status_code,403)

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_worker_rechecks_company_grant_and_stale_post(self):
        from apps.accounts.models import UserCompanyAccess
        conn, bank = self.agro_bank()
        external = BlingBankAccount.objects.create(connection=conn,external_id='12',description='Bling Agro')
        link = BlingBankLink.objects.create(account=bank,external=external,start_date=self.start,actor=self.actor)
        user = User.objects.create_user('agro-bank-user')
        grant = UserCompanyAccess.objects.create(company_id=2,user=user,
            rules={'core.view_finance':True,'core.fetch_bling':True})
        self.client.force_login(user)
        self.client.post(reverse('company_context'), {'company':'2'})
        url = reverse('bling_bank_refresh',args=[bank.pk])
        for value in ['', '1', ['2','2']]:
            self.assertEqual(self.client.post(url, {'bling_company':value, 'mode':'open'}).status_code,409)
        self.assertEqual(self.client.post(url, {'bling_company':'2','mode':'open'}).status_code,200)
        run = link.runs.get()
        self.page(run,[self.row()])
        grant.rules={'core.view_finance':True}
        grant.save()
        self.page(run,[]).assert_not_called()
        self.assertEqual(run.status,'FAILED')
        self.assertFalse(link.entries.exists())
        self.assertEqual(self.client.post(url, {'bling_company':'2','mode':'open'}).status_code,403)
        self.assertEqual(self.client.get(reverse('bling_bank_statement',args=[bank.pk])).status_code,200)
