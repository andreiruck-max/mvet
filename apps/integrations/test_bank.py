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

    def test_latest_day_alone_does_not_hide_a_gap_in_wallet_history(self):
        self.complete(self.queue(start=self.today),[])
        self.assertIn(self.start.strftime('%d/%m/%Y'),svc.balance_badge(self.account)['label'])
        repair=svc.enqueue(actor=self.actor,link_id=self.link.pk,automatic=True)
        self.assertEqual((repair.start,repair.end),(self.start,self.today))
        self.complete(repair,[])
        self.assertEqual(svc.balance_badge(self.account)['symbol'],'✓')

    def test_historical_refresh_today_does_not_certify_stale_current_day(self):
        self.complete(self.queue(),[])
        self.link.days.filter(date=self.today).update(checked_at=timezone.now()-timedelta(days=1))
        self.complete(self.queue(end=self.start),[])
        self.assertNotEqual(svc.balance_badge(self.account)['symbol'],'✓')

    def test_large_wallet_pages_are_published_once_with_exact_signed_total(self):
        run=self.queue()
        for page in range(6):
            self.page(run,[self.row(str(page*100+i+1),valor='0.11',debCred='D') for i in range(100)])
        self.assertFalse(self.link.entries.exists())
        self.page(run,[]);self.page(run,[])
        self.assertEqual(self.link.entries.count(),600)
        self.assertEqual(svc.comparison(self.link,self.start,self.today)['remote_balance'],D('34'))
        self.assertIn('66,00',svc.balance_badge(self.account)['label'])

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

    def test_hourly_scheduler_freshness_and_missing_days_without_opening(self):
        self.link.automatic=False
        self.link.save()
        self.assertEqual(svc.refresh_accounts(),1)
        self.assertEqual(svc.refresh_accounts(),0)
        run=self.link.runs.get()
        self.assertEqual(svc.balance_badge(self.account)['state'],'busy')
        self.complete(run,[])
        self.assertEqual(svc.balance_badge(self.account)['state'],'match')
        self.assertEqual(svc.refresh_accounts(),0)
        self.link.days.filter(date=self.today).update(checked_at=timezone.now()-timedelta(hours=1))
        self.assertEqual(svc.balance_badge(self.account)['state'],'stale')
        self.assertEqual(svc.refresh_accounts(),1)
        current=self.link.runs.latest('pk')
        self.assertEqual(current.start,self.today)
        self.complete(current,[])
        self.link.days.filter(date=self.start).delete()
        self.assertEqual(svc.balance_badge(self.account)['state'],'incomplete')
        self.assertEqual(svc.refresh_accounts(),1)
        repair=self.link.runs.latest('pk')
        self.assertEqual(repair.start,self.start)
        self.complete(repair,[self.row(valor='0.01')])
        badge=svc.balance_badge(self.account)
        self.assertEqual((badge['state'],badge['difference'],badge['checked']),('mismatch',D('-0.01'),repair.finished_at))
        self.assertFalse(FinancialEntry.objects.exists() or FinancialTitle.objects.exists() or FinancialOperation.objects.exists())
        self.account.refresh_from_db()
        self.assertEqual(self.account.opening_balance,100)

    def test_bulk_high_volume_priority_deduplication_and_throttle(self):
        other=FinancialAccount.objects.create(name='M PAGO',kind='WALLET',opening_date=self.start)
        external=BlingBankAccount.objects.create(connection=self.conn,external_id='45',description='Mercado Pago')
        wallet=svc.configure(actor=self.actor,account_id=other.pk,external=external,start_date=self.start,opening_balance=0,automatic=False)
        url=reverse('bling_bank_overview')+'?company=1'
        user=User.objects.create_user('reader')
        user.user_permissions.add(Permission.objects.get(codename='view_finance'))
        self.client.force_login(user)
        self.assertEqual(self.client.post(url,{'bling_company':'1'}).status_code,403)
        self.client.force_login(self.actor)
        self.assertEqual(self.client.get(url).json()['queued'],None)
        self.assertFalse(BlingBankRun.objects.exists())
        self.assertEqual(self.client.post(url,{'bling_company':'1'}).json()['queued'],2)
        self.assertEqual(self.client.post(url,{'bling_company':'1'}).json()['queued'],0)
        self.assertEqual(BlingBankRun.objects.count(),2)
        limit = svc.bling.BlingError('Limite do Bling atingido. Aguarde.')
        limit.retry_seconds = 900
        with patch('apps.integrations.bling.read',side_effect=limit) as read:
            self.assertTrue(svc.tick())
            self.assertIn('idContaFinanceira=45',read.call_args.args[0])
            self.assertFalse(svc.tick())
            read.assert_called_once()
        self.assertEqual(svc.balance_badge(other)['state'],'failure')
        self.assertIn('Limite do Bling',self.client.get(url).json()['html'])
        self.assertEqual(wallet.runs.get().attempts,1)
        self.assertGreater(wallet.runs.get().next_attempt,timezone.now()+timedelta(minutes=14))
        self.assertIn('fila pausada',svc.balance_badge(self.account)['message'])

    def test_worker_once_starts_without_browser_and_keeps_payment_runner_separate(self):
        from django.core.management import call_command
        with patch('apps.integrations.management.commands.bling_worker.payment_tick') as payment, \
             patch('apps.integrations.management.commands.bling_worker.tick'), \
             patch('apps.integrations.management.commands.bling_worker.close_old_connections'), \
             patch('apps.integrations.bling.read',return_value={'data':[]}) as read:
            call_command('bling_worker',once=True)
            payment.assert_called_once()
            read.assert_called_once()
        self.assertEqual(self.link.runs.get().phase,'E')

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_bulk_scope_and_stale_tab(self):
        conn,bank=self.agro_bank()
        ext=BlingBankAccount.objects.create(connection=conn,external_id='12',description='Agro')
        link=BlingBankLink.objects.create(account=bank,external=ext,start_date=self.start,actor=self.actor)
        url=reverse('bling_bank_overview')+'?company=2'
        self.assertEqual(self.client.post(url,{'bling_company':'1'}).status_code,409)
        result=self.client.post(url,{'bling_company':'2'}).json()
        self.assertEqual(set(result['badges']),{str(bank.pk)})
        self.assertEqual(link.runs.count(),1)
        self.assertFalse(self.link.runs.exists())
        self.assertEqual(self.client.get(reverse('bling_bank_overview')+'?company=1').status_code,409)

    @override_settings(COMPANY_CONTEXT_ENABLED=True)
    def test_group_read_only_badges_and_two_automatic_queues(self):
        conn,bank = self.agro_bank()
        external = BlingBankAccount.objects.create(connection=conn,external_id='12',description='Agro')
        link = BlingBankLink.objects.create(account=bank,external=external,start_date=self.start,actor=self.actor)
        from .bank_services import refresh_accounts
        self.assertEqual(refresh_accounts(),2)
        self.assertEqual(refresh_accounts(),0)
        url = reverse('group_bank_status')
        self.assertNotEqual(self.client.get(url).status_code,200)
        self.client.post(reverse('company_context'),{'company':'group'})
        html = self.client.get(url).json()['html']
        for name in ('Mercadovet','MVet Agro',bank.name,self.account.name,'12345678000299'):
            self.assertIn(name,html)
        self.assertNotIn('synthetic',html)
        self.assertNotEqual(self.client.post(url).status_code,200)
        self.assertEqual((link.runs.count(),self.link.runs.count()),(1,1))
