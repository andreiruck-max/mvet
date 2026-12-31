from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.company_context import CompanyScope
from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.finance.models import FinancialAccount, FinancialEntry, FinancialTitle
from apps.reporting.selectors import dre
from . import services
from .models import ChartOfAccount, ClassificationRule, Expense, ExpenseRevision
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroExpenseTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={
            'cnpj': '12345678000299', 'active': True, 'cutover_date': self.cutoff})
        self.bank = FinancialAccount.objects.create(company_id=2, name='Conta exclusiva Agro',
            kind='BANK', opening_balance=500, opening_date=self.cutoff)
        self.rent = ChartOfAccount.objects.create(company_id=2, code='04', nature='OPERATING', name='Locação Agro')
        self.client.force_login(self.admin)
        self.select('2')
        self.new = reverse('agro_expense_new')
        self.flow = reverse('agro_cash_flow')
        self.values = dict(company='2', key=uuid4(), description='Aluguel da Agro', amount='100.00',
            category=self.rent.pk, document_date=self.today, competence=self.today, due_date=self.today,
            account=self.bank.pk, cost_center='Depósito')
        self.period = {'start': self.today, 'end': self.today}

    def select(self, company):
        self.client.post(reverse('company_context'), {'company':company})

    def create(self, **changes):
        values = dict(self.values, key=uuid4(), **changes)
        response = self.client.post(self.new, values)
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        obj = Expense.objects.get(key=values['key'])
        self.assertRedirects(response, reverse('agro_expense_detail', args=[obj.pk]))
        return obj

    def settle(self, obj, principal=40, **changes):
        url = reverse('agro_payment', args=[obj.title_id])
        values = dict(company='2', revision=obj.title.revision, key=uuid4(), account=self.bank.pk,
            date=self.today, principal=principal, interest=0, discount=0, actual=principal)
        values.update(changes)
        for _ in range(2):
            self.assertRedirects(self.client.post(url, values), url)
        obj.refresh_from_db()
        return obj.title.operations.latest('pk')

    def test_expense_accrues_once_payment_reversal_and_cancellation(self):
        expense = self.create()
        self.assertEqual(expense.title.company_id, 2)
        self.assertFalse(FinancialEntry.objects.exists())
        self.assertEqual(dre(self.period, company_id=2)['result'], -100)
        self.assertEqual(dre(self.period)['result'], 0)
        response = self.client.get(reverse('company_payables'))
        self.assertContains(response, reverse('agro_payment', args=[expense.title_id]))
        self.assertEqual(response.context['total'], 100)
        operation = self.settle(expense, interest=2, actual=42, notes='Juros do boleto')
        self.assertEqual(FinancialEntry.objects.get().amount, -42)
        self.assertEqual(dre(self.period, company_id=2)['result'], -102)
        response = self.client.get(reverse('agro_expenses'))
        self.assertEqual((response.context['paid'], response.context['pending']), (40, 60))
        self.assertNotContains(self.client.get(reverse('agro_expenses'), {'invoice':1}), expense.description)
        url = reverse('agro_expense_cancel', args=[expense.pk])
        data = dict(company='2', revision=0, reason='Documento indevido')
        self.assertEqual(self.client.post(url, data).status_code, 400)
        undo = reverse('agro_payment_reverse', args=[expense.title_id, operation.pk])
        self.assertEqual(self.client.post(undo, dict(date=self.today, reason='Erro')).status_code, 409)
        self.assertEqual(self.client.post(undo, dict(company='2', date=self.today, reason='Erro')).status_code, 302)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        expense.refresh_from_db()
        self.assertEqual(expense.title.status, 'CANCELLED')
        self.assertEqual(dre(self.period, company_id=2)['result'], 0)
        self.assertEqual(self.client.get(self.flow).context['current'], 500)
        self.assertEqual(self.client.get(reverse('agro_expenses'), {'status':'cancelled'}).context['amount'], 0)
        self.assertContains(self.client.get(reverse('agro_payment', args=[expense.title_id])), 'Estornado')

    def test_cash_default_future_partial_and_unassigned(self):
        self.pay(self.expense())
        tomorrow = self.today + timedelta(days=1)
        obj = self.create(due_date=tomorrow)
        self.create(account='', amount=15, description='Água sem previsão')
        self.settle(obj, date=tomorrow)
        cash = self.client.get(self.flow)
        self.assertContains(cash, 'Realizado hoje')
        self.assertNotContains(cash, 'Água sem previsão')
        self.assertNotContains(cash, self.account.name)
        self.assertEqual((cash.context['current'], cash.context['closing']), (500, 460))
        self.assertEqual(cash.context['days'][1]['debits'], 40)
        projected = self.client.get(self.flow, {'mode':'projected'})
        self.assertContains(projected, 'Água sem previsão')
        self.assertEqual(projected.context['closing'], 385)
        self.assertEqual(projected.context['days'][1]['debits'], 100)
        by_bank = self.client.get(self.flow, {'mode':'projected', 'account':self.bank.pk})
        self.assertEqual(by_bank.context['closing'], 400)
        self.assertNotContains(by_bank, 'Água sem previsão')
        self.assertEqual(self.client.get(self.flow, {'start':tomorrow,'end':tomorrow}).context['current'], 500)
        self.assertIn('account', self.client.get(self.flow, {'account': self.account.pk}).context['form'].errors)
        self.assertEqual(self.client.get(reverse('agro_statement', args=[self.bank.pk]),
            {'start':tomorrow,'end':tomorrow}).context['closing'], 460)

    def test_chart_and_rule_edits_preserve_recognised_expense(self):
        payload = dict(company='2', name='Aluguel da empresa', category=self.rent.pk, priority=1,
                       field='description', operator='CONTAINS', value='aluguel', active='on')
        chart = reverse('agro_chart')
        self.assertRedirects(self.client.post(reverse('agro_expense_rule_new'), payload), chart)
        rule = ClassificationRule.objects.get(company_id=2)
        expense = self.create(category='')
        before = expense.category_snapshot, expense.rule_snapshot, expense.title_id
        self.assertEqual(expense.rule_snapshot['id'], rule.pk)
        category_edit = reverse('agro_chart_edit', args=[self.rent.pk])
        rule_edit = reverse('agro_expense_rule_edit', args=[rule.pk])
        change = dict(company='2', code='04', nature='OPERATING', name='Novo nome',
                      postable='on', active='on')
        self.assertRedirects(self.client.post(category_edit, change), chart)
        self.assertEqual(self.client.post(category_edit, dict(change, code='09')).status_code, 200)
        self.assertEqual(self.client.post(rule_edit, dict(payload, category=self.category.pk)).status_code, 200)
        self.assertEqual(self.client.post(rule_edit, dict(payload, company=1)).status_code, 409)
        self.assertRedirects(self.client.post(rule_edit, dict(payload, name='Nova regra', value='locação')), chart)
        expense.refresh_from_db()
        self.rent.refresh_from_db()
        rule.refresh_from_db()
        self.assertEqual((self.rent.code, self.rent.name), ('04', 'Novo nome'))
        self.assertEqual((rule.name, rule.category_id), ('Nova regra', self.rent.pk))
        self.assertEqual((expense.category_snapshot, expense.rule_snapshot, expense.title_id), before)
        self.assertEqual(FinancialTitle.objects.filter(company_id=2).count(), 1)
        self.assertEqual(dre(self.period, company_id=2)['expenses']['OPERATING'], 100)
        self.assertFalse(FinancialEntry.objects.exists())

    def test_rule_recurrence_replay_and_stop(self):
        self.rule(value='Aluguel', priority=1)
        data = dict(company='2', name='Aluguel mensal', category=self.rent.pk, priority=2,
                    field='description', operator='CONTAINS', value='aluguel', active='on')
        self.assertRedirects(self.client.post(reverse('agro_expense_rule_new'), data), reverse('agro_chart'))
        rule = ClassificationRule.objects.get(company_id=2)
        obj = self.create(category='', recurrence_enabled='on')
        self.assertEqual((obj.classification, obj.rule_snapshot['id']), ('RULE', rule.pk))
        url = reverse('agro_expense_recurrence', args=[obj.pk])
        preview = self.client.post(url, dict(company=2, months=2))
        self.assertContains(preview, 'Confirmar geração')
        values = dict(company=2, months=2, preview_hash=preview.context['form'].initial['preview_hash'], action='confirm')
        for _ in range(2):
            self.assertEqual(self.client.post(url, values).status_code, 302)
        self.assertEqual(obj.occurrences.filter(company_id=2, title__company_id=2, category=self.rent).count(), 2)
        self.assertEqual(self.client.post(reverse('agro_expense_stop', args=[obj.pk]), {'company':2}).status_code, 302)
        self.assertEqual(self.client.post(url, values).status_code, 200)
        self.assertEqual(FinancialTitle.objects.count(), 3)
        self.select('1')
        self.assertNotContains(self.client.get(reverse('expense_configuration')), rule.name)
        self.assertEqual(self.client.get(reverse('expense_rule_edit', args=[rule.pk])).status_code, 404)

    def test_noncash_and_master_edit_preserve_ledger(self):
        category = ChartOfAccount.objects.create(company_id=2, code='05', nature='DEPRECIATION', name='Depreciação')
        obj = self.create(category=category.pk, account='')
        self.assertIsNone(obj.title_id)
        self.assertEqual(dre(self.period, company_id=2)['expenses']['DEPRECIATION'], 100)
        expense = self.create()
        self.settle(expense)
        url = reverse('agro_expense_update', args=[expense.pk])
        values = dict(self.values, revision=0, title_revision=0, amount=130, reason='Reajuste')
        self.assertEqual(self.client.post(url, values).status_code, 400)
        values.update(title_revision=1, amount=39)
        self.assertEqual(self.client.post(url, values).status_code, 400)
        values.update(amount=130)
        self.assertEqual(self.client.post(url, values).status_code, 302)
        expense.refresh_from_db()
        self.assertEqual(expense.title.remaining, 90)
        self.assertEqual(ExpenseRevision.objects.get().company_id, 2)
        self.assertEqual(FinancialEntry.objects.get().amount, -40)
        self.assertEqual(self.client.post(reverse('agro_expense_cancel', args=[obj.pk]),
            dict(company=2, revision=0, reason='Erro')).status_code, 302)

    def test_scopes_permissions_and_duplicate_submissions(self):
        primary = self.expense()
        self.assertEqual(self.client.get(reverse('agro_expense_detail',args=[primary.pk])).status_code, 404)
        for company in ('1', ['2', '2'], ''):
            self.assertEqual(self.client.post(self.new, dict(self.values, company=company)).status_code, 409)
        for field, value in [('category', self.category.pk), ('account', self.account.pk)]:
            self.assertIn(field, self.client.post(self.new, {**self.values, field:value}).context['form'].errors)
        for _ in range(2):
            self.assertEqual(self.client.post(self.new, self.values).status_code, 302)
        obj = Expense.objects.get(company_id=2)
        self.assertEqual(self.client.post(reverse('agro_payment',args=[obj.title_id]), {}).status_code, 409)
        self.select('1')
        for name in ('expense_detail','expense_edit','expense_recurrence'):
            self.assertEqual(self.client.get(reverse(name,args=[obj.pk])).status_code, 404)
        self.assertEqual(self.client.post(self.new, self.values).status_code, 403)
        self.select('group')
        self.assertEqual(self.client.get(self.flow).status_code, 403)
        self.assertEqual(self.client.post(self.new, self.values).status_code, 403)
        self.admin._mvet_company_scope = CompanyScope((1,))
        with self.assertRaises(PermissionDenied):
            services.create_expense(actor=self.admin, company_id=2, key=uuid4(), data=self.data())
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
                                         rules={'core.operate_expenses':True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertNotContains(self.client.get(self.new), self.bank.name)
        self.assertEqual(self.client.get(self.flow).status_code, 403)
        self.assertEqual(self.client.get(reverse('agro_payment',args=[obj.title_id])).status_code, 403)
        self.assertEqual(self.client.get(reverse('agro_expense_update',args=[obj.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('agro_expense_recurrence',args=[obj.pk])).status_code, 403)
        self.create(account='', description='Despesa sem acesso ao banco')

    def test_postgres_enforces_owner_and_no_orphans(self):
        expense = self.create()
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExpenseRevision.objects.create(expense=expense, company_id=1, actor=self.admin, number=1,
                                           reason='Inválido', before={}, after={})
        for account in (self.account, self.bank):
            with self.assertRaises(IntegrityError), transaction.atomic():
                FinancialTitle.objects.create(company_id=2, source='expense', direction='PAY', category='OPERATING',
                    amount=15, description='Sem origem', date=self.today, due_date=self.today, account=account, actor=self.admin)
                with connection.cursor() as cursor:
                    cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')

    def test_bulk_conflict_rollback_replay_and_company_boundary(self):
        a = self.create()
        b = self.create()
        primary = self.expense()
        url = reverse('agro_expense_bulk')
        values = dict(company='2', expense_ids=[a.pk,b.pk], action='review', account=self.bank.pk, date=self.today)
        self.assertEqual(self.client.post(url, dict(values, expense_ids=[primary.pk])).status_code, 400)
        review = self.client.post(url, values)
        self.assertContains(review, 'Confirmar baixa de 2 despesas')
        data = dict(company='2', action='confirm', preview=review.context['preview'])
        self.select('1')
        self.assertEqual(self.client.post(reverse('expense_bulk_payment'), data).status_code, 400)
        self.select('2')
        self.settle(b)
        self.assertEqual(self.client.post(url, data).status_code, 400)
        self.assertEqual(FinancialEntry.objects.count(), 1)
        data['preview'] = self.client.post(url, values).context['preview']
        for _ in range(2):
            self.assertRedirects(self.client.post(url, data), reverse('agro_expenses'))
        self.assertEqual(FinancialEntry.objects.count(), 3)
        self.assertEqual(self.client.get(self.flow).context['current'], 300)
        self.assertEqual(self.client.get(reverse('company_payables'), {'status':'paid'}).context['total'], 200)
        self.assertEqual(primary.title.remaining, 100)

    def test_deactivated_forecast_account_cannot_hide_an_open_title(self):
        self.create()
        FinancialAccount.objects.filter(pk=self.bank.pk).update(active=False)
        response = self.client.get(self.flow, {'mode':'projected'})
        self.assertEqual(response.context['unallocated']['pay'], 100)
        self.assertEqual(response.context['closing'], -100)
        self.assertNotContains(response, self.bank.name)

    def test_group_cash_requires_both_grants_and_shows_only_posted_ledger(self):
        url = reverse('group_cash')
        self.pay(self.expense())
        self.settle(self.create())
        self.assertEqual(self.client.get(url).status_code, 403)
        self.select('group')
        self.assertEqual(self.client.post(url).status_code, 405)
        response = self.client.get(url, {'mode':'projected','period':'today'})
        self.assertEqual(response.context['closing'], dict(date=self.today, primary=900, agro=460, total=1360))
        self.assertNotContains(response, self.bank.name)
        self.assertNotContains(response, self.account.name)
        UserCompanyAccess.objects.create(user=self.operator, company_id=1, can_view_group=True,
                                         rules={'core.view_finance':True})
        other = UserCompanyAccess.objects.create(user=self.operator, company_id=2, can_view_group=True)
        self.client.force_login(self.operator)
        self.select('group')
        self.assertEqual(self.client.get(url).status_code, 403)
        other.rules = {'core.view_finance':True}
        other.save()
        self.assertContains(self.client.get(url), 'Caixa do grupo')
        other.can_view_group = False
        other.save()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_classification_changes_require_csrf_owner_and_current_revision(self):
        obj = self.create(category='')
        self.assertEqual(dre(self.period, company_id=2)['expenses']['NONE'], 100)
        classify = reverse('agro_expense_classify', args=[obj.pk])
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        session = client.session
        session['company_selection'] = '2'
        session.save()
        payload = dict(company='2', category=self.rent.pk, revision=0, reason='Ajustar centro de custo')
        self.assertEqual(client.post(classify, payload).status_code, 403)
        client.get(reverse('agro_expense_detail', args=[obj.pk]))
        payload['csrfmiddlewaretoken'] = client.cookies['csrftoken'].value
        self.assertEqual(client.post(classify, dict(payload, category=self.category.pk)).status_code, 400)
        self.assertEqual(client.post(classify, payload).status_code, 302)
        self.assertEqual(client.post(classify, payload).status_code, 400)
        self.assertEqual(ExpenseRevision.objects.get().company_id, 2)
        self.assertEqual(dre(self.period, company_id=2)['expenses']['OPERATING'], 100)
        self.assertEqual(self.client.post(reverse('agro_expense_cancel', args=[obj.pk]), payload).status_code, 400)

    @override_settings(COMPANY_CONTEXT_ENABLED=False)
    def test_no_access_without_multi_company_feature(self):
        for path in [self.new, self.flow, reverse('group_cash'), reverse('agro_expenses')]:
            self.assertEqual(self.client.get(path).status_code, 403)

    def test_pay_remaining_on_due_date_without_duplicate(self):
        due = self.today + timedelta(days=5)
        expense = self.create(due_date=due)
        self.settle(expense)
        title = expense.title
        url = reverse('agro_payment', args=[title.pk])
        self.assertContains(self.client.get(url), 'Pagar no vencimento')
        data = dict(company='2', action='pay', account=self.bank.pk, revision=title.revision)
        self.assertRedirects(self.client.post(url, data), url)
        self.assertContains(self.client.post(url, data), 'Pagamento não registrado')
        title.refresh_from_db()
        self.assertEqual(title.remaining, 0)
        self.assertEqual(title.operations.count(), 2)
        op = title.operations.get(date=due)
        self.assertEqual((op.company_id, op.actual), (2, 60))
        self.assertEqual(op.entries.get().account_id, self.bank.pk)
        self.assertFalse(FinancialEntry.objects.filter(company_id=1).exists())
        self.assertFalse(hasattr(title, 'due_payment'))

    def test_due_refuses_wrong_owner_old_revision_and_overdue(self):
        title = self.create().title
        url = reverse('agro_payment', args=[title.pk])
        data = dict(company='2', action='pay', account=self.bank.pk, revision=title.revision)
        self.assertEqual(self.client.post(url, dict(data, company='1')).status_code, 409)
        for change in [dict(action='cancel'), dict(key=uuid4()), dict(action=['pay','pay'])]:
            self.assertEqual(self.client.post(url, dict(data, **change)).status_code, 409)
        for change in [dict(account=self.account.pk), dict(revision=99)]:
            self.assertContains(self.client.post(url, dict(data, **change)), 'Pagamento não registrado')
        from unittest.mock import patch
        with patch('django.utils.timezone.localdate', return_value=self.today + timedelta(days=1)):
            self.assertNotContains(self.client.get(url), 'Pagar no vencimento')
            self.assertContains(self.client.post(url, data), 'Pagamento não registrado')
        self.select('1')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertFalse(title.operations.exists())

    def test_agro_due_alert_resolves_on_payment(self):
        from apps.notifications.services import refresh
        expense = self.create()
        self.title_url = reverse('agro_payment', args=[expense.title_id])
        api = reverse('notifications_api')
        refresh()
        results = self.client.get(api, {'kind':'DUE'}).json()['results']
        self.assertEqual([row['url'] for row in results], [self.title_url])
        self.settle(expense, principal=100)
        refresh()
        self.assertEqual(self.client.get(api, {'kind':'DUE'}).json()['count'], 0)
        self.assertEqual(self.client.get(api, {'kind':'DUE','state':'resolved'}).json()['count'], 1)

    def test_agro_dre_manual_origin_keeps_competence_after_payment(self):
        obj = self.create()
        self.settle(obj)
        page = self.client.get(reverse('agro_dre'), self.period)
        group, = page.context['report']['groups']
        self.assertEqual((group['amount'], page.context['report']['result']), (100, -100))
        detail = self.client.get(group['url'])
        self.assertEqual(detail.context['total'], 100)
        row, = detail.context['page']
        self.assertEqual(row['url'], reverse('agro_expense_detail', args=[obj.pk]))
        self.assertEqual(self.client.get(row['url']).status_code, 200)
        self.assertEqual(self.client.get(detail.context['new_expense']).context['form'].initial['category'], self.rent.pk)
        self.assertEqual(self.client.get(page.context['lines'][-1]['url']).context['total'], -100)

    def test_agro_accrual_report_api_and_exports(self):
        from io import BytesIO
        from zipfile import ZipFile
        from decimal import Decimal
        self.create(description='Locação teste', amount='21.70')
        self.create(description='Fora do filtro', amount='15.60')
        url = reverse('expense_report')
        api = reverse('expense_report_api')
        params = dict(self.period, q='Locação', category=self.rent.pk)
        page = self.client.get(url, params)
        self.assertContains(page, 'Locação Agro')
        self.assertContains(page, reverse('agro_expenses')+'?')
        self.assertEqual(page.context['totals']['OPERATING'], Decimal('21.70'))
        self.assertEqual(self.client.get(api, params).json()['totals']['OPERATING'], '21.70')
        self.assertEqual(self.client.post(api, params).status_code, 405)
        query = page.context['export_query']
        self.assertIn('accrual=1', query)
        file = reverse('report_export', args=['expenses','xlsx']) + '?' + query
        with ZipFile(BytesIO(self.client.get(file).content)) as book:
            sheet = book.read('xl/worksheets/sheet1.xml').decode()
            self.assertIn('12345678000299', sheet)
            self.assertIn('Locação Agro', sheet)
            self.assertIn('21.70', sheet)
            self.assertNotIn('15.60', sheet)
            self.assertIn('21.70', book.read('xl/worksheets/sheet2.xml').decode())
        pdf = reverse('report_export', args=['expenses','pdf']) + '?' + query
        self.assertTrue(self.client.get(pdf).content.startswith(b'%PDF'))
        listing = self.client.get(reverse('agro_expenses'), dict(params, status='active'))
        self.assertNotIn('accrual=', listing.context['export_query'])
        path = reverse('report_export', args=['expenses','xlsx']) + '?' + listing.context['export_query']
        with ZipFile(BytesIO(self.client.get(path).content)) as book:
            sheet = book.read('xl/worksheets/sheet1.xml').decode()
            self.assertIn('Locação teste', sheet)
            self.assertNotIn('Fora do filtro', sheet)
        other = ChartOfAccount.objects.filter(company_id=1).first()
        for target in [api, url, reverse('report_export', args=['expenses','xlsx'])]:
            self.assertEqual(self.client.get(target, dict(params, category=other.pk)).status_code, 400)
        self.select('1')
        self.assertEqual(self.client.get(file).status_code, 409)
        self.assertNotContains(self.client.get(url), 'Locação Agro')
        self.select('group')
        for target in [api, url, file]:
            self.assertEqual(self.client.get(target).status_code, 403)

    def test_agro_expense_view_permission_does_not_export(self):
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2, rules={'core.view_expense_reports':True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(reverse('expense_report_api')).status_code, 200)
        self.assertNotContains(self.client.get(reverse('expense_report')), 'Exportar Excel')
        file = reverse('report_export', args=['expenses','pdf'])
        self.assertEqual(self.client.get(file).status_code, 403)
        grant.rules = {'core.export_expenses':True}
        grant.save()
        self.assertEqual(self.client.get(reverse('expense_report')).status_code, 403)
        self.assertEqual(self.client.get(file).status_code, 403)
