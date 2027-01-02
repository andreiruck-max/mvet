from uuid import uuid4

from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockBalance, StockMovement
from .models import Sale, SalesChannel, TaxRule
from .tests import Fixture


class ManualAgroSetup(Fixture):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults={'active': True, 'cnpj': '12345678000299'})
        channel = SalesChannel.objects.create(company_id=2, name='Loja Agro')
        rule = TaxRule.objects.create(company_id=2, name='Regra Agro', rate=7,
                                      starts_on=self.company.cutover_date, base='REVENUE')
        self.balance = StockBalance.objects.create(company_id=2, location=self.location,
            product=self.product, quantity=3, value=30, average_cost=10)
        self.client.force_login(self.actor)
        self.select('2')
        self.url = reverse('agro_manual_new')
        self.data = {'sales_company': '2', 'key': str(uuid4()), 'revision': 0,
            'channel': channel.pk, 'location': self.location.pk, 'products_amount': '100',
            'tax_rule': rule.pk, 'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 0,
            'form-0-product': self.product.pk, 'form-0-quantity': '2',
            'extras-TOTAL_FORMS': 1, 'extras-INITIAL_FORMS': 0,
            'extras-0-name': 'MDR', 'extras-0-amount': '3'}

    def select(self, value):
        session = self.client.session
        session['company_selection'] = value
        session.save()

    def create(self):
        response = self.client.post(self.url, self.data)
        self.assertEqual(response.status_code, 302, response.content[-1500:])
        self.sale = Sale.objects.get(company_id=2)
        self.detail = reverse('agro_manual_detail', args=[self.sale.pk])
        self.assertRedirects(response, self.detail)
        self.post = {'sales_company': '2', 'revision': 1, 'action': 'confirm'}


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class ManualAgroTests(ManualAgroSetup, TestCase):
    def test_agro_cash_export(self):
        from io import BytesIO
        from zipfile import ZipFile
        self.commission_sale()
        self.receive_agro(20)
        url = reverse('agro_cash_flow')
        for mode, value in [('actual', 20), ('projected', 100)]:
            params = dict(mode=mode, export='xlsx')
            response = self.client.get(url, params)
            self.assertEqual(response.status_code, 200)
            with ZipFile(BytesIO(response.content)) as book:
                sheet = book.read('xl/worksheets/sheet1.xml')
                self.assertIn(b'12345678000299', sheet)
                self.assertIn(f'<v>{value}'.encode(), sheet)
                self.assertIn(b'FF14532D', book.read('xl/styles.xml'))
            self.assertTrue(self.client.get(url, dict(params, export='pdf')).content.startswith(b'%PDF'))
        self.assertEqual(self.client.get(url, dict(params, account=-1)).status_code, 400)
        self.select('1')
        self.assertEqual(self.client.get(url, params).status_code, 403)

    def test_agro_negative_margin_notification(self):
        from apps.notifications.services import refresh
        self.data['products_amount'] = '15'
        self.create()
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        refresh()
        api = reverse('notifications_api')
        results = self.client.get(api, {'kind':'MARGIN'}).json()['results']
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['severity'], 'CRITICAL')
        link = reverse('sale_detail', args=[self.sale.pk]) + '?origin_company=2'
        self.assertEqual(results[0]['url'], link)
        self.assertEqual(self.client.get(link).status_code, 200)
        self.select('1')
        self.assertEqual(self.client.get(api, {'kind':'MARGIN'}).json()['count'], 0)
        self.assertEqual(self.client.get(link).status_code, 409)
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_sales_report':True, 'core.view_margins':True})
        self.client.force_login(self.operator)
        self.select('2')
        report = self.client.get(api, {'kind':'MARGIN'}).json()['results'][0]['url']
        self.assertTrue(report.startswith(reverse('agro_sales_report') + '?'))
        self.assertContains(self.client.get(report), self.sale.invoice_number)
        self.assertEqual(self.client.get(link).status_code, 403)
        grant.rules = {'core.view_sales_report':True}
        grant.save()
        self.assertEqual(self.client.get(api, {'kind':'MARGIN'}).json()['count'], 0)

    def test_lifecycle(self):
        form = self.client.get(self.url).context['form']
        self.assertEqual(form['channel'].value(), self.data['channel'])
        self.assertEqual(form['tax_rule'].value(), self.data['tax_rule'])
        self.assertNotContains(self.client.get(self.url), self.channel.name)
        self.create()
        self.assertRedirects(self.client.post(self.url, self.data), self.detail)
        self.assertContains(self.client.get(reverse('agro_manual')), self.detail)
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.cmv, self.sale.tax_amount, self.sale.contribution), (20, 7, 70))
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 1)
        self.client.post(self.detail, dict(self.post, revision=2, action='cancel', reason='Devolução'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'CANCELLED')
        self.balance.refresh_from_db()
        self.assertEqual((self.balance.quantity, self.balance.value), (3, 30))
        self.assertEqual(StockBalance.objects.get(company_id=1).quantity, 10)
        self.assertFalse(FinancialTitle.objects.exists())

    def test_cost_preview(self):
        self.create()
        self.client.post(self.detail, self.post)
        url = reverse('agro_manual_cost', args=[self.sale.pk])
        data = {'key': str(uuid4()), 'revision': 2, 'reason': 'Correção', 'sales_company': '2',
                f'cost_{self.sale.items.get().pk}': '12'}
        page = self.client.post(url, data)
        self.assertRedirects(self.client.post(url, dict(data, confirm=1,
            preview_token=page.context['preview_token'])), self.detail)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.cmv, self.sale.effective_cmv), (20, 24))
        self.balance.refresh_from_db()
        self.assertEqual(self.balance.value, 10)

    def test_isolation(self):
        self.assertEqual(self.client.post(self.url, dict(self.data, sales_company=1)).status_code, 409)
        for key, value in [('channel', self.channel.pk), ('tax_rule', self.rule.pk)]:
            self.assertEqual(self.client.post(self.url, {**self.data, key: value}).status_code, 200)
        self.assertFalse(Sale.objects.exists())
        self.create()
        for selection in ['1', 'group']:
            self.select(selection)
            self.assertEqual(self.client.get(self.detail).status_code, 403)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
                                        rules={'core.view_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertNotContains(self.client.get(self.detail), 'Confirmar venda')
        self.assertEqual(self.client.post(self.detail, self.post).status_code, 403)
        self.assertEqual(self.client.get(reverse('agro_manual_products')).status_code, 403)

    def test_operator_without_bling_grants_and_tax_recalculation(self):
        from django.utils import timezone
        from datetime import timedelta
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
            rules={'core.view_sales': True, 'core.operate_sales': True, 'core.confirm_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.data['date'] = timezone.localdate()
        self.create()
        self.client.post(self.detail, self.post)
        self.assertNotContains(self.client.get(self.detail), 'CMV original')
        self.assertEqual(self.client.post(self.detail, dict(self.post, action='cancel',
            revision=2, reason='Teste')).status_code, 403)
        self.client.force_login(self.actor)
        self.select('2')
        url = reverse('agro_tax_change', args=[self.data['tax_rule']])
        self.client.post(url, {'sales_company': '2', 'effective_from': timezone.localdate() - timedelta(days=1),
            'rate': '8', 'base': 'REVENUE', 'reason': 'Revisão da alíquota', 'revision': 0})
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.tax_amount, 8)
        self.assertEqual(self.sale.tax_revisions.get().before_amount, 7)

    def test_no_cost_and_stale_edit(self):
        self.balance.delete()
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'DRAFT')
        url = reverse('agro_manual_edit', args=[self.sale.pk])
        self.assertRedirects(self.client.post(url, dict(self.data, revision=1, customer_name='Cliente')), self.detail)
        self.client.post(url, dict(self.data, revision=1, customer_name='Alteração antiga'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.customer_name, 'Cliente')
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())

    def test_receivable_collection_replay_reversal_and_cancellation(self):
        from apps.finance.models import FinancialAccount, FinancialEntry
        self.data.update(discount='4', shipping_received='6', revenue_target='80')
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        today = self.sale.date
        self.assertEqual(self.sale.revenue, 80)
        self.assertFalse(FinancialTitle.objects.exists())
        url = reverse('agro_receivable', args=[self.sale.pk])
        listing = reverse('agro_receivables')
        self.assertContains(self.client.get(listing, {'mode': 'new'}), url)
        self.assertContains(self.client.get(url), '102,00')
        data = dict(action='register', sales_company='2', revision=2, due_date=today)
        self.assertRedirects(self.client.post(url, data), url)
        self.client.post(url, data)
        title = FinancialTitle.objects.get()
        self.assertEqual((title.amount, title.company_id, title.sale_id), (102, 2, self.sale.pk))
        self.assertFalse(FinancialEntry.objects.exists())
        account = FinancialAccount.objects.create(company_id=2, name='Banco Agro', kind='BANK', opening_date=today)
        foreign = FinancialAccount.objects.create(company_id=1, name='Banco principal', kind='BANK', opening_date=today)
        payment = dict(action='receive', sales_company='2', key=uuid4(), revision=0, date=today,
                       principal='50', interest='2', discount='1', actual='51', notes='Teste', account=account.pk)
        self.assertEqual(self.client.post(url, dict(payment, sales_company='1')).status_code, 409)
        self.client.post(url, dict(payment, account=foreign.pk))
        self.client.post(url, dict(payment, principal='104', actual='105'))
        self.assertFalse(FinancialEntry.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(url, payment), url)
        entry = FinancialEntry.objects.get()
        self.assertEqual((entry.amount, entry.account_id, entry.company_id), (51, account.pk, 2))
        from apps.reporting.selectors import financial_result
        period = {'start': today, 'end': today}
        self.assertEqual(financial_result(period, company_id=2)['income'], 2)
        self.assertEqual(financial_result(period, company_id=1)['income'], 0)
        statement = reverse('agro_statement', args=[account.pk])
        self.assertEqual(self.client.get(statement).context['closing'], 51)
        self.assertContains(self.client.get(statement), url)
        self.assertEqual(self.client.get(listing).context['total'], 52)
        cancel = dict(self.post, action='cancel', reason='Devolução', revision=2)
        self.client.post(self.detail, cancel)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'CONFIRMED')
        final = dict(payment, key=uuid4(), revision=1, principal=52, actual=52, discount=0, interest=0)
        self.assertRedirects(self.client.post(url, final), url)
        self.assertEqual(self.client.get(listing).context['total'], 0)
        self.assertContains(self.client.get(url), 'Recebido')
        for op in title.operations.all():
            undo = reverse('agro_receive_reverse', args=[self.sale.pk, op.pk])
            self.assertRedirects(self.client.post(undo, dict(date=today, reason='Erro', sales_company='2')), url)
        self.assertEqual(self.client.get(statement).context['closing'], 0)
        self.assertContains(self.client.get(statement), url, count=4)
        self.assertEqual(financial_result(period, company_id=2)['income'], 0)
        self.assertEqual(sum(e.amount for e in FinancialEntry.objects.all()), 0)
        self.assertEqual(self.client.get(listing).context['total'], 102)
        self.client.post(self.detail, cancel)
        title.refresh_from_db()
        self.assertEqual((title.status, title.settled), ('CANCELLED', 0))
        self.assertEqual(self.client.get(listing).context['total'], 0)

    def test_receivable_permissions_and_database_origin(self):
        from django.db import IntegrityError, transaction
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        url = reverse('agro_receivable', args=[self.sale.pk])
        with self.assertRaises(IntegrityError), transaction.atomic():
            FinancialTitle.objects.create(sale=self.sale, company_id=2, source='sale', category='PRINCIPAL',
                direction='RECEIVE', amount=99, actor=self.actor, date=self.sale.date, due_date=self.sale.date)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
                                       rules={'core.view_finance': True, 'core.view_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(reverse('agro_receivables')).status_code, 200)
        self.assertEqual(self.client.post(url, dict(sales_company='2', action='register',
                         revision=2, due_date=self.sale.date)).status_code, 403)
        self.assertFalse(FinancialTitle.objects.exists())

    def test_future_receipt_reserves_principal_without_cash_today(self):
        from datetime import timedelta
        from apps.finance.models import FinancialAccount, FinancialEntry
        self.create()
        self.client.post(self.detail, self.post)
        today = self.sale.date
        future = today + timedelta(days=2)
        url = reverse('agro_receivable', args=[self.sale.pk])
        data = dict(action='register', sales_company='2', revision=2, due_date=future)
        self.client.post(url, dict(data, due_date=today - timedelta(days=1)))
        self.assertFalse(FinancialTitle.objects.exists())
        self.client.post(url, data)
        account = FinancialAccount.objects.create(company_id=2, name='Banco Agro', kind='BANK', opening_date=today)
        payment = dict(action='receive', sales_company='2', key=uuid4(), revision=0, date=future,
                       principal=100, interest=0, discount=0, actual=100, account=account.pk)
        self.assertRedirects(self.client.post(url, payment), url)
        title = FinancialTitle.objects.get()
        self.assertEqual(title.display_status, 'Baixa futura')
        self.assertEqual(title.remaining, 0)
        self.assertFalse(FinancialEntry.objects.filter(operation__date__lte=today).exists())
        undo = reverse('agro_receive_reverse', args=[self.sale.pk, title.operations.get().pk])
        self.client.post(undo, dict(date=today, reason='Antecipado', sales_company='2'))
        self.assertEqual(FinancialEntry.objects.filter(operation__date=future).count(), 2)
        title.refresh_from_db()
        self.assertEqual(title.remaining, 100)

    def commission_sale(self, basis='PROFIT'):
        from apps.commissions.models import AgroPlan
        self.rule_url = reverse('agro_commission_channel', args=[self.data['channel']])
        self.config = dict(previous=0, name='Parceiro Agro', percent='10', basis=basis, sales_company='2')
        self.assertRedirects(self.client.post(self.rule_url, self.config), reverse('agro_commissions'))
        self.create()
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        self.sale.refresh_from_db()
        self.plan = AgroPlan.objects.get()
        self.partner_url = reverse('agro_commission_partner', args=[self.plan.rule.partner_id])
        self.receivable = reverse('agro_receivable', args=[self.sale.pk])
        self.client.post(self.receivable, dict(sales_company='2', action='register',
                         revision=2, due_date=self.sale.date))

    def receive_agro(self, amount, days=0, *, rejected=False):
        from datetime import timedelta
        from apps.finance.models import FinancialAccount
        account, _ = FinancialAccount.objects.get_or_create(company_id=2, name='Agro',
            defaults={'kind': 'BANK', 'opening_date': self.sale.date})
        data = dict(action='receive', sales_company='2', key=uuid4(),
                    revision=FinancialTitle.objects.get(sale=self.sale).revision, date=self.sale.date + timedelta(days=days),
                    principal=amount, interest=0, discount=0, actual=amount, account=account.pk)
        response = self.client.post(self.receivable, data)
        if rejected:
            self.assertTrue(response.context["form"].non_field_errors())
        else:
            self.assertRedirects(response, self.receivable)

    def test_profit_automatic_adjustments_and_payment(self):
        from decimal import Decimal as D
        from apps.commissions.models import AgroPayment, CommissionPlan
        from apps.finance.models import FinancialEntry
        self.commission_sale()
        self.assertEqual(self.sale.commission, 7)
        self.assertEqual(self.sale.contribution, 63)
        self.assertFalse(CommissionPlan.objects.exists())
        balance = lambda: self.client.get(self.partner_url).context['balance']
        self.assertEqual(balance(), 0)
        self.receive_agro(50)
        self.assertEqual(balance(), D('3.50'))
        payment = dict(action='pay', key=uuid4(), reason='PIX sintético', amount='3.50', sales_company='2')
        self.client.post(self.partner_url, dict(payment, amount='3.51'))
        self.assertFalse(AgroPayment.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(self.partner_url, payment), self.partner_url)
        self.assertEqual(AgroPayment.objects.count(), 1)
        self.assertEqual(FinancialEntry.objects.count(), 1)
        self.assertEqual(balance(), 0)
        self.client.post(self.rule_url, dict(self.config, previous=self.plan.rule_id, percent='25'))
        self.client.post(reverse('agro_tax_change', args=[self.data['tax_rule']]),
            dict(sales_company='2', effective_from=self.sale.date, rate='9', base='REVENUE',
                 reason='Revisão', revision=0))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission, D('6.80'))
        self.assertEqual(balance(), D('-0.10'))
        from apps.commissions.agro_statements import project
        from apps.commissions.agro_closing import calculate
        partner = self.plan.rule.partner
        month = self.sale.date.replace(day=1)
        snapshot = calculate(partner,month)
        args = (partner,month,snapshot,None,'payment',{})
        blocks = project(*args,show_tax=True)[2]
        self.assertEqual(blocks[0].rows[-1][1],D('0.10'))
        self.assertEqual(blocks[1].rows[0][1:],['Imposto','7,0000%','9,0000%',D('-0.20')])
        self.assertEqual(project(*args)[2][1].rows[0][2:4],[None,None])
        self.assertNotIn('Revisões da Agro',[section.title for section in blocks])
        url = reverse('agro_manual_cost', args=[self.sale.pk])
        data = {'key': str(uuid4()), 'revision': self.sale.revision, 'reason': 'CMV', 'sales_company': '2',
                f'cost_{self.sale.items.get().pk}': '12'}
        page = self.client.post(url, data)
        self.assertRedirects(self.client.post(url, dict(data, confirm=1,
            preview_token=page.context['preview_token'])), self.detail)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission, D('6.40'))
        self.assertEqual(self.sale.corrections.filter(company_id=2).count(), 2)
        self.assertEqual(balance(), D('-0.30'))
        self.assertContains(self.client.get(self.partner_url), 'Alteração de imposto')
        self.assertContains(self.client.get(self.partner_url), 'Revisão de custo')
        self.receive_agro(50)
        self.assertEqual(balance(), D('2.90'))
        undo = dict(action='undo', reverse_id=AgroPayment.objects.get().pk,
                    reason='Correção', key=uuid4(), sales_company='2')
        self.client.post(self.partner_url, undo)
        self.client.post(self.partner_url, undo)
        self.assertEqual(balance(), D('6.40'))
        self.assertEqual(AgroPayment.objects.count(), 2)

    def test_commission_future_and_cancel(self):
        self.data.update(shipping_received='10', discount='10')
        self.commission_sale('PRODUCTS')
        self.assertEqual(self.sale.commission, 9)
        self.receive_agro(50)
        self.receive_agro(50, days=2)
        self.assertEqual(self.client.get(self.partner_url).context['balance'], 4.5)
        for op in FinancialTitle.objects.get().operations.all():
            self.client.post(reverse('agro_receive_reverse', args=[self.sale.pk, op.pk]),
                             dict(sales_company='2', date=self.sale.date, reason='Estorno'))
        self.assertEqual(self.client.get(self.partner_url).context['balance'], 0)
        self.client.post(self.detail, dict(self.post, revision=2, action='cancel', reason='Teste'))
        self.assertEqual(self.client.get(self.partner_url).context['pending'], 0)

    def test_agro_commission_isolation(self):
        from apps.commissions.models import AgroRule
        from django.db import IntegrityError, transaction
        self.commission_sale()
        self.assertEqual(self.client.get(reverse('agro_commission_channel', args=[self.channel.pk])).status_code, 404)
        self.assertEqual(self.client.post(self.rule_url, dict(self.config, sales_company='1')).status_code, 409)
        self.client.post(self.rule_url, self.config)
        self.assertEqual(AgroRule.objects.count(), 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AgroRule.objects.create(channel=self.channel, partner=self.plan.rule.partner,
                                    basis='PROFIT', percent=10, actor=self.actor)
        self.select('1')
        self.assertEqual(self.client.get(self.partner_url).status_code, 403)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
                                       rules={'core.view_sales': True, 'core.operate_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(self.partner_url).status_code, 403)

    def test_rounding_on_unequal_installments(self):
        from decimal import Decimal as D
        from apps.commissions.agro import release
        from django.utils import timezone
        day = timezone.localdate()
        sale = Sale(status='CONFIRMED', date=day, products_amount=D('100'), commission=D('10.01'),
                    commission_installments=[{'due_date': day.isoformat(), 'amount': str(x)} for x in [20, 80]])
        self.assertEqual(release(sale, D('20'), 'PROFIT'), D('5.01'))
        self.assertEqual(release(sale, D('60'), 'PROFIT'), D('7.51'))
        self.assertEqual(release(sale, D('100'), 'PROFIT'), D('10.01'))
        self.assertEqual(release(sale, D('20'), 'PRODUCTS'), D('2.00'))

    def test_agro_uses_existing_commission_permission_only(self):
        from django.contrib.auth.models import Permission
        from apps.commissions.models import AgroPartner, AgroPayment, AgroPlan, AgroRule
        models = [AgroPartner, AgroPayment, AgroPlan, AgroRule]
        for model in models:
            self.assertEqual(model._meta.default_permissions, ())
        self.assertFalse(Permission.objects.filter(content_type__app_label='commissions',
            content_type__model__in=[model._meta.model_name for model in models]).exists())
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
                                         rules={'core.manage_commissions': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(reverse('agro_commissions')).status_code, 200)

    def return_data(self, **changes):
        self.sale.refresh_from_db()
        self.return_url = reverse('agro_return', args=[self.sale.pk])
        data = dict(sales_company='2', key=str(uuid4()), revision=self.sale.revision,
                    item_id=self.sale.items.get().pk, quantity='1', amount='50', reason='Troca de produto')
        data.update(changes)
        return data

    def preview_return(self, **changes):
        data = self.return_data(**changes)
        response = self.client.post(self.return_url, data)
        self.assertContains(response, 'Confirmar devolução', msg_prefix=str(response.context['form'].errors))
        return dict(data, action='confirm', token=response.context['token'])

    def test_agro_daily_forecast_after_partial_return(self):
        self.commission_sale()
        self.receive_agro(20)
        url = reverse('agro_cash_flow')
        projected = {'mode': 'projected'}
        self.assertEqual(self.client.get(url, projected).context['closing'], 100)
        data = self.preview_return()
        self.assertRedirects(self.client.post(self.return_url, data), self.return_url)
        self.assertEqual(self.client.get(url).context['closing'], 20)
        response = self.client.get(url, projected)
        self.assertEqual(response.context['closing'], 50)
        self.assertEqual(response.context['unallocated']['receive'], 30)
        self.assertContains(response, self.receivable)
        totals = self.client.get(url, dict(projected, category='all_classified')).context['totals']
        self.assertEqual((totals['received'], totals['receivable']), (20, 30))
        rows = self.client.get(reverse('agro_titles'), {'status':'pending', 'source':'sale'}).context['page']
        self.assertEqual(rows[0].remaining, 30)

    def test_partial_return(self):
        from decimal import Decimal as D
        from .models import AgroReturn
        from apps.finance.models import FinancialEntry
        self.commission_sale()
        self.receive_agro(80)
        entries = FinancialEntry.objects.count()
        data = self.preview_return()
        self.assertContains(self.client.get(self.detail), self.return_url)
        self.assertFalse(AgroReturn.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(self.return_url, data), self.return_url)
        self.assertEqual(AgroReturn.objects.count(), 1)
        self.sale.refresh_from_db()
        self.balance.refresh_from_db()
        self.assertEqual((self.balance.quantity, self.balance.value), (2, 20))
        self.assertEqual((self.sale.revenue, self.sale.effective_cmv, self.sale.tax_amount,
                          self.sale.commission), (50, 10, D('3.50'), D('3.35')))
        title = FinancialTitle.objects.get()
        self.assertEqual((title.amount, title.remaining, title.customer_credit), (100, 0, 30))
        self.assertEqual(FinancialEntry.objects.count(), entries)
        self.assertEqual(self.client.get(self.partner_url).context['balance'], D('3.35'))
        self.assertEqual(self.client.get(reverse('agro_receivables')).context['total'], 0)
        self.assertContains(self.client.get(reverse('agro_receivables'), {'mode':'credit'}), self.receivable)
        self.client.post(self.detail, dict(self.post, revision=self.sale.revision, action='cancel', reason='Erro'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'CONFIRMED')

    def test_return_guard_and_stale_preview(self):
        from .models import AgroReturn
        self.commission_sale()
        for changes in [dict(quantity='2'), dict(quantity='3'), dict(amount='100'), dict(amount='0'),
                        dict(quantity='0'), dict(manual_tax='1'), dict(item_id=999999)]:
            data = self.return_data(**changes)
            self.assertNotContains(self.client.post(self.return_url, data), 'Confirmar devolução')
        data = self.preview_return()
        self.assertContains(self.client.post(self.return_url, dict(data, token='bad')), 'Prévia inválida')
        self.assertContains(self.client.post(self.return_url, dict(data, amount='40')), 'Valores alterados')
        self.receive_agro(20)
        self.assertContains(self.client.post(self.return_url, data), 'Valores alterados')
        self.assertEqual(self.client.post(self.return_url, dict(data, sales_company=1)).status_code, 409)
        for selection in ['1', 'group']:
            self.select(selection)
            self.assertEqual(self.client.post(self.return_url, data).status_code, 403)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
                                        rules={'core.view_sales': True, 'core.operate_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.post(self.return_url, data).status_code, 403)
        self.assertFalse(AgroReturn.objects.exists())

    def test_multiple_returns_receivable_and_rollback(self):
        from unittest.mock import patch
        from .models import AgroReturn
        self.commission_sale('PRODUCTS')
        self.receive_agro(20)
        data = self.preview_return(quantity='0.5', amount='25')
        with patch('apps.sales.agro_returns.record_revision', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.client.post(self.return_url, data)
        self.assertFalse(AgroReturn.objects.exists())
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 1)
        for _ in range(2):
            data = self.preview_return(quantity='0.5', amount='25')
            self.assertRedirects(self.client.post(self.return_url, data), self.return_url)
        self.assertEqual(self.client.get(reverse('agro_receivables')).context['total'], 30)
        self.assertEqual(self.client.get(self.partner_url).context['balance'], 2)
        self.receive_agro(31, rejected=True)
        self.assertEqual(FinancialTitle.objects.get().remaining, 30)
        self.receive_agro(30)
        self.assertEqual(FinancialTitle.objects.get().remaining, 0)
        self.assertEqual(self.client.get(self.partner_url).context['balance'], 5)
        self.balance.refresh_from_db()
        self.assertEqual((self.balance.quantity, self.balance.value), (2, 20))

    def test_manual_tax_and_late_title(self):
        self.data.update(tax_override='8', tax_reason='Ajuste da NF', tax_rule='')
        self.create()
        self.client.post(self.detail, self.post)
        data = self.preview_return(manual_tax='3')
        self.assertRedirects(self.client.post(self.return_url, data), self.return_url)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.tax_amount, 5)
        self.client.post(reverse('agro_receivable', args=[self.sale.pk]), dict(
            sales_company='2', action='register', revision=self.sale.revision, due_date=self.sale.date))
        title = FinancialTitle.objects.get()
        self.assertEqual((title.amount, title.remaining), (50, 50))

    def test_return_future_receipt(self):
        self.commission_sale()
        self.receive_agro(15, 1)
        data = self.return_data()
        self.assertContains(self.client.post(self.return_url, data), 'Estorne a baixa futura')
        undo = reverse('agro_receive_reverse', args=[self.sale.pk, FinancialTitle.objects.get().operations.get().pk])
        self.client.post(undo, dict(date=self.sale.date, reason='Antecipado', sales_company='2'))
        self.assertContains(self.client.post(self.return_url, data), 'Confirmar devolução')

    def test_return_outstanding(self):
        from apps.purchases.agro_coverage import outstanding
        self.create()
        self.client.post(self.detail, self.post)
        self.data.update({'key': str(uuid4()), 'form-0-quantity': '4'})
        self.client.post(self.url, self.data)
        self.sale = Sale.objects.filter(company_id=2).latest("pk")
        self.detail = reverse("agro_manual_detail", args=[self.sale.pk])
        response = self.client.post(self.detail, self.post, follow=True)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, "CONFIRMED", [str(m) for m in response.context["messages"]])
        data = self.preview_return(amount='10')
        self.assertRedirects(self.client.post(self.return_url, data), self.return_url)
        self.balance.refresh_from_db()
        self.assertEqual(self.balance.quantity, -2)
        self.assertEqual(list(outstanding(self.product, self.location, 2))[0][1], 2)

    def test_return_kit_historical_parts_and_corrected_cost(self):
        from decimal import Decimal as D
        from apps.products.models import Product, ProductComposition
        kit = Product.objects.create(sku='KIT-TEST', name='Kit teste', kind='KIT')
        other = Product.objects.create(sku='PART', name='Componente')
        StockBalance.objects.create(company_id=2, location=self.location, product=other,
                                    quantity=4, value=20, average_cost=5)
        ProductComposition.objects.create(kit=kit, component=self.product, quantity=1)
        ProductComposition.objects.create(kit=kit, component=other, quantity=2)
        self.data['form-0-product'] = kit.pk
        self.commission_sale()
        ProductComposition.objects.filter(kit=kit).update(quantity=3)
        url = reverse('agro_manual_cost', args=[self.sale.pk])
        change = dict(key=str(uuid4()), revision=2, reason='Custo corrigido', sales_company='2')
        change[f'cost_{self.sale.items.get().pk}'] = '22'
        preview = self.client.post(url, change)
        self.client.post(url, dict(change, confirm=1, preview_token=preview.context['preview_token']))
        data = self.preview_return()
        self.assertRedirects(self.client.post(self.return_url, data), self.return_url)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.cmv, self.sale.effective_cmv), (40, 22))
        entries = StockMovement.objects.filter(operation__kind='PARTIAL_RETURN')
        self.assertEqual(list(entries.order_by('product_id').values_list('quantity','value')), [(1, 11), (2, 11)])
        self.client.post(reverse('agro_tax_change', args=[self.data['tax_rule']]),
                         dict(sales_company='2', effective_from=self.sale.date, rate='9', base='REVENUE',
                              reason='Revisão após retorno', revision=0))
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.tax_amount, self.sale.commission), (D('4.50'), D('2.05')))

    def test_settled_title_preserves_export_precision(self):
        from decimal import Decimal
        for owner in (1, 2):
            title = FinancialTitle(company_id=owner, source='sale', amount=Decimal('20.00'),
                                   settled=Decimal('20.00'))
            title.returned_total = Decimal('0.00')
            self.assertEqual(str(title.remaining), '0.00')
            title.returned_total = Decimal('1.00')
            self.assertEqual(str(title.remaining), '0.00')
            self.assertEqual(title.customer_credit, 1 if owner == 2 else 0)

    def finish_return(self, **changes):
        data = self.preview_return(**changes)
        self.assertRedirects(self.client.post(self.return_url, data), self.return_url)
        self.sale.refresh_from_db()
        return self.sale.items.get().partial_returns.latest('pk')

    def undo_return(self, row):
        data = dict(action='undo', sales_company='2', return_id=row.pk, revision=self.sale.revision, reason='Erro')
        page = self.client.post(self.return_url, data, follow=True)
        self.sale.refresh_from_db()
        return page

    def test_final_return_and_undo_chain(self):
        self.commission_sale()
        self.receive_agro(100)
        first = self.finish_return()
        second = self.finish_return()
        self.assertEqual((self.sale.revenue, self.sale.effective_cmv, self.sale.commission), (0, 0, 0))
        self.assertEqual(FinancialTitle.objects.get().customer_credit, 100)
        self.assertContains(self.undo_return(first), 'Estorne primeiro')
        for row in (second, first):
            self.assertContains(self.undo_return(row), 'Devolução estornada.')
        self.balance.refresh_from_db()
        self.assertEqual((self.balance.quantity, self.balance.value), (1, 10))
        self.assertEqual((self.sale.revenue, self.sale.effective_cmv, self.sale.commission), (100, 20, 7))
        self.assertEqual(FinancialTitle.objects.get().customer_credit, 0)
        self.finish_return(quantity='2', amount='100')

    def test_return_before_title_undo(self):
        self.create()
        self.client.post(self.detail, self.post)
        row = self.finish_return()
        self.client.post(reverse('agro_receivable', args=[self.sale.pk]), dict(
            sales_company='2', action='register', revision=self.sale.revision, due_date=self.sale.date))
        self.assertEqual(FinancialTitle.objects.get().amount, 50)
        self.assertContains(self.undo_return(row), 'Devolução estornada.')
        self.assertEqual(FinancialTitle.objects.get().remaining, 100)

    def test_refund_lifecycle(self):
        self.commission_sale()
        self.receive_agro(80)
        self.refund_after_receipt()

    def refund_after_receipt(self):
        from apps.finance.models import FinancialEntry, FinancialAccount, FinancialOperation
        row = self.finish_return()
        title = FinancialTitle.objects.get()
        account = FinancialAccount.objects.get(company_id=2)
        data = dict(action='refund', sales_company='2', account=account.pk, revision=title.revision,
                    amount='30', reason='PIX', key=str(uuid4()))
        self.assertContains(self.client.post(self.receivable, dict(data, amount='31'), follow=True), 'superior ao crédito')
        for _ in range(2):
            self.assertRedirects(self.client.post(self.receivable, data), self.receivable)
        out = FinancialOperation.objects.get(kind='REFUND')
        self.assertEqual(out.entries.get().amount, -30)
        self.assertContains(self.client.get(reverse('agro_statement', args=[account.pk])), 'Reembolso venda')
        self.assertNotContains(self.client.get(reverse('agro_receivables'), {'mode':'credit'}), self.receivable)
        self.assertContains(self.undo_return(row), 'Estorne o reembolso')
        title.refresh_from_db()
        self.assertEqual(title.customer_credit, 0)
        self.client.post(self.receivable, dict(data, action='undo_refund', revision=title.revision,
                                               key=str(uuid4()), refund=out.pk))
        self.assertEqual(sum(FinancialEntry.objects.values_list('amount', flat=True)), 80)
        self.assertEqual(title.customer_credit, 30)
        self.assertContains(self.undo_return(row), 'Devolução estornada.')

    def test_partner_cash_and_monthly_close(self):
        from datetime import timedelta, datetime, time
        from unittest.mock import patch
        from django.utils import timezone
        from apps.commissions.models import AgroClosing, AgroPayment
        from apps.finance.models import FinancialAccount, FinancialEntry
        self.commission_sale()
        self.receive_agro(100)
        account = FinancialAccount.objects.get(company_id=2)
        data = dict(action='pay', key=str(uuid4()), amount='7', reason='PIX feito', sales_company='2',
                    bank_account=account.pk)
        for _ in range(2):
            self.assertRedirects(self.client.post(self.partner_url, data), self.partner_url)
        payment = AgroPayment.objects.get()
        self.assertEqual(payment.bank_operation.entries.get().amount, -7)
        self.assertContains(self.client.get(reverse('agro_statement', args=[account.pk])), 'PIX feito')
        route = reverse('agro_commission_closing', args=[self.plan.rule.partner_id])
        month = self.sale.date.replace(day=1)
        following = (month + timedelta(days=32)).replace(day=1)
        close = dict(month=month.strftime('%Y-%m'), sales_company='2')
        self.assertEqual(self.client.get(route).context['summary']['paid'], '7.00')
        self.client.post(route, close)
        self.assertFalse(AgroClosing.objects.exists())
        later = timezone.make_aware(datetime.combine(following, time(12)))
        with patch('django.utils.timezone.now', return_value=later):
            # The first session may have expired by the next monthly close.
            self.client.force_login(self.actor)
            self.select('2')
            self.finish_return()
            for _ in range(2):
                self.assertEqual(self.client.post(route, close).status_code, 302)
            prior = AgroClosing.objects.get().snapshot
            self.assertEqual((prior['positive'], prior['paid'], prior['balance']), ('7.00','7.00','0.00'))
            current = self.client.get(route).context['summary']
            self.assertEqual((current['negative'], current['balance']), ('-3.65','-3.65'))
            self.client.post(self.partner_url, dict(action='undo', key=str(uuid4()), reverse_id=payment.pk,
                                                    reason='Duplicidade', sales_company='2'))
            self.assertEqual(self.client.get(route).context['summary']['balance'], '3.35')
            self.assertEqual(self.client.get(route, close).context['summary'], prior)
            self.assertEqual(sum(FinancialEntry.objects.values_list('amount', flat=True)), 100)

    def test_cash_permissions(self):
        from apps.commissions.models import AgroPayment
        from apps.finance.models import FinancialAccount
        self.commission_sale()
        self.receive_agro(100)
        self.finish_return()
        account = FinancialAccount.objects.get(company_id=2)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True, rules={
            'core.manage_commissions': True, 'core.view_finance': True, 'core.operate_finance': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertNotContains(self.client.get(self.partner_url), 'bank_account')
        self.client.post(self.partner_url, dict(action='pay', key=str(uuid4()), reason='PIX',
                         amount='1', sales_company='2', bank_account=account.pk))
        self.assertFalse(AgroPayment.objects.exists())
        response = self.client.post(self.receivable, dict(action='refund', key=str(uuid4()), reason='PIX',
            sales_company='2', amount='10', account=account.pk, revision=FinancialTitle.objects.get().revision))
        self.assertEqual(response.status_code, 403)

    def test_refund_is_limited_to_collected_principal(self):
        from apps.finance.models import FinancialAccount
        self.commission_sale()
        account = FinancialAccount.objects.create(company_id=2, name='Desconto', kind='BANK',
                                                   opening_date=self.sale.date)
        self.client.post(self.receivable, dict(action='receive', sales_company='2', key=uuid4(),
            revision=FinancialTitle.objects.get().revision, date=self.sale.date, principal=100,
            interest=3, discount=10, actual=93, notes='Desconto e juros', account=account.pk))
        self.finish_return(quantity='2', amount='100')
        title = FinancialTitle.objects.get()
        self.assertEqual(title.customer_credit, 90)
        for amount in ('40', '50'):
            self.assertRedirects(self.client.post(self.receivable, dict(action='refund', key=str(uuid4()),
                reason='PIX', sales_company='2', amount=amount, account=account.pk,
                revision=title.revision)), self.receivable)
            title.refresh_from_db()
        self.assertEqual(title.customer_credit, 0)
        self.assertNotContains(self.client.get(reverse('agro_receivables'), {'mode':'credit'}), self.receivable)
        self.assertEqual(self.client.get(reverse('agro_receivables')).context['total'], 0)

    def prepare_terms(self):
        from datetime import timedelta
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.url = reverse('agro_receivable', args=[self.sale.pk])
        self.later = self.sale.date + timedelta(days=7)
        return {'action':'register', 'sales_company':'2', 'revision':self.sale.revision,
                'due_date':self.sale.date, 'terms-TOTAL_FORMS':1, 'terms-INITIAL_FORMS':0,
                'terms-0-due':self.later, 'terms-0-amount':'65.00'}

    def test_installment_replay_and_rejection(self):
        from django.db import transaction, DatabaseError
        data = self.prepare_terms()
        for key, value in [('terms-0-due', self.sale.date), ('terms-0-amount','100'),
                           ('terms-0-amount','-1'), ('terms-0-amount','1.001'), ('terms-TOTAL_FORMS',60)]:
            self.client.post(self.url, {**data, key:value})
            self.assertFalse(FinancialTitle.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(self.url,data), self.url)
        title = FinancialTitle.objects.get()
        self.assertEqual(title.receipt_plan[0]['amount'],'35.00')
        with self.assertRaises(DatabaseError), transaction.atomic():
            FinancialTitle.objects.filter(pk=title.pk).update(receipt_plan=[])

    def test_split_cash_out_of_order_return_and_reversal(self):
        from apps.finance.models import FinancialAccount, FinancialEntry
        data = self.prepare_terms()
        self.assertRedirects(self.client.post(self.url,data), self.url)
        today = self.sale.date
        bank = FinancialAccount.objects.create(company_id=2,name='Agro',kind='BANK',opening_date=today)
        def cash(end):
            return self.client.get(reverse('agro_cash_flow'), {'mode':'projected','start':today,'end':end}).context
        self.assertEqual(cash(today)['closing'],35)
        self.assertEqual(cash(self.later)['closing'],100)
        self.assertEqual(len(cash(self.later)['page']),2)
        payment = dict(action='receive',sales_company='2',key=uuid4(),revision=0,date=today,
                       principal='40',actual='40',interest=0,discount=0,account=bank.pk)
        for n in [0,1,3]:
            self.client.post(self.url,dict(payment,receipt_number=n))
        self.assertFalse(FinancialEntry.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(self.url,dict(payment,receipt_number=2)),self.url)
        op = FinancialEntry.objects.get().operation
        self.assertEqual(op.receipt_number,2)
        self.assertEqual(cash(today)['closing'],75)
        row = self.finish_return()
        self.assertEqual(cash(self.later)['closing'],50)
        self.assertEqual(self.client.get(self.url).context['parts'][0]['balance'],10)
        self.undo_return(row)
        self.assertEqual(cash(self.later)['closing'],100)
        undo = reverse('agro_receive_reverse',args=[self.sale.pk,op.pk])
        self.assertRedirects(self.client.post(undo,dict(sales_company='2',date=today,reason='Erro')),self.url)
        self.assertEqual(cash(today)['closing'],35)
        self.assertEqual(self.client.get(self.url).context['parts'][1]['balance'],65)

    def test_agenda_filters_and_preselects_independent_term(self):
        from datetime import timedelta
        from unittest.mock import patch
        data = self.prepare_terms()
        self.assertRedirects(self.client.post(self.url,data),self.url)
        def agenda(**params):
            return self.client.get(reverse('agro_receivables'),dict(mode='due',**params))
        response = agenda()
        self.assertEqual(response.context['total'],100)
        self.assertContains(response,self.url+'?parcela=2')
        self.assertEqual(agenda(start=self.later).context['total'],65)
        self.assertEqual(agenda(end=self.sale.date).context['total'],35)
        self.assertEqual(agenda(q='inexistente').context['total'],0)
        self.assertContains(agenda(start=self.later,end=self.sale.date),'ordem das datas')
        with patch('django.utils.timezone.localdate', return_value=self.sale.date+timedelta(days=1)):
            self.assertEqual(agenda(bucket='late').context['total'],35)
            self.assertEqual(agenda(bucket='future').context['total'],65)
        form = self.client.get(self.url,{'parcela':2}).context['form']
        self.assertEqual((form.initial['receipt_number'],form.initial['principal']), (2,65))

    def test_agenda_exports_respect_company_permission_and_filter(self):
        from io import BytesIO
        from zipfile import ZipFile
        data = self.prepare_terms()
        self.client.post(self.url, data)
        url = reverse('agro_receivables')
        query = dict(mode='due', start=self.later, export='xlsx')
        response = self.client.get(url,query)
        with ZipFile(BytesIO(response.content)) as book:
            sheet = book.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'parcela 2/2', sheet)
            self.assertNotIn(b'parcela 1/2', sheet)
        self.assertTrue(self.client.get(url,dict(query,export='pdf')).content.startswith(b'%PDF'))
        UserCompanyAccess.objects.create(company_id=2,user=self.operator,rules={'core.view_finance':True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(url,query).status_code,403)
        self.assertNotContains(self.client.get(url,{'mode':'due'}),'Exportar Excel')

    def schedule(self, single=False):
        data = self.prepare_terms()
        if single:
            data.update({'terms-TOTAL_FORMS':0, 'due_date':self.later})
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.change = reverse('agro_reschedule', args=[self.sale.pk])
        self.proposal = dict(sales_company=2, revision=0, reason='Acordo de prazo',
                             due_1=self.sale.date if single else self.later,
                             due_2=self.later+(self.later-self.sale.date))
        return FinancialTitle.objects.get()

    def confirmation(self):
        preview = self.client.post(self.change, self.proposal)
        self.assertContains(preview, 'Confirmar acordo')
        return dict(sales_company=2, action='confirm', token=preview.context['token'])

    def test_reschedule_preview_history_replay_and_filter(self):
        from django.db import DatabaseError, transaction
        from apps.finance.models import FinancialEntry
        title = self.schedule()
        request = self.confirmation()
        self.assertFalse(title.reschedules.exists())
        self.client.post(self.change, dict(request,token=request['token']+'x'))
        self.assertEqual(self.client.post(self.change, dict(request,sales_company=1)).status_code,409)
        self.assertFalse(title.reschedules.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(self.change, request), self.url)
        title.refresh_from_db()
        self.assertEqual(title.revision,1)
        self.assertEqual(title.due_date,self.sale.date)
        self.assertEqual(title.next_due,self.later)
        record = title.reschedules.get()
        self.assertEqual(record.actor,self.actor)
        self.assertContains(self.client.get(self.url),'Acordo de prazo')
        self.assertFalse(FinancialEntry.objects.exists())
        for action in [lambda: title.reschedules.update(reason='x'), record.delete]:
            with self.assertRaises(DatabaseError), transaction.atomic():
                action()
        query = dict(mode='due',shift='changed',end=self.later)
        page = self.client.get(reverse('agro_receivables'),query)
        self.assertEqual(page.context['total'],35)
        self.assertContains(page, 'Original ')
        self.proposal.update(revision=1, due_1=self.sale.date)
        self.client.post(self.change,self.confirmation())
        self.assertEqual(title.reschedules.count(),2)
        self.assertEqual(self.client.get(reverse('agro_receivables'),query).context['total'],0)

    def test_reschedule_single_moves_cash_into_period(self):
        from decimal import Decimal
        from apps.finance.models import FinancialAccount
        title = self.schedule(single=True)
        today = self.sale.date
        FinancialAccount.objects.create(company_id=2,name='Agro',kind='BANK',opening_date=today)
        def closing(day):
            return self.client.get(reverse('agro_cash_flow'),dict(mode='projected',start=today,end=day)).context['closing']
        self.assertEqual(closing(today),0)
        self.client.post(self.change,self.confirmation())
        self.assertEqual(closing(today),100)
        self.assertEqual(closing(self.later),100)
        params = dict(mode='projected', start=today, end=today, category='PRINCIPAL')
        data = self.client.get(reverse('cash_api'), params).json()['classified_days']
        self.assertEqual(len(data), 1)
        self.assertEqual((data[0]['date'], Decimal(data[0]['receivable'])), (today.isoformat(), 100))
        rows = self.client.get(reverse('agro_titles'), dict(start=today, end=today)).context['page']
        self.assertEqual(rows[0].display_due, today)
        self.assertEqual(self.client.get(reverse('agro_receivables'),dict(mode='due',end=today)).context['total'],100)
        title.refresh_from_db()
        self.assertEqual(title.next_due,today)
        self.assertEqual(title.due_date,self.later)

    def test_reschedule_stale_receipt_permission_and_order(self):
        from apps.finance.models import FinancialAccount
        title = self.schedule()
        today = self.sale.date
        bank = FinancialAccount.objects.create(company_id=2,name='Agro',kind='BANK',opening_date=today)
        for fields in [dict(due_2=today),dict(reason=' '),dict(due_1=today,due_2=self.later)]:
            self.assertNotContains(self.client.post(self.change,dict(self.proposal,**fields)),'Confirmar acordo')
        request = self.confirmation()
        self.client.post(self.url,dict(action='receive',sales_company=2,key=uuid4(),revision=0,date=today,
                         principal=35,actual=35,interest=0,discount=0,account=bank.pk,receipt_number=1))
        self.client.post(self.change,request)
        self.assertFalse(title.reschedules.exists())
        self.proposal.update(revision=1)
        self.client.post(self.change,self.confirmation())
        self.assertEqual(title.reschedules.get().after[0],str(today))
        UserCompanyAccess.objects.create(company_id=2,user=self.operator,rules={
            'core.view_finance':True,'core.operate_finance':True,'core.receive_titles':True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(self.change).status_code,403)
        self.assertEqual(self.client.post(self.change,request).status_code,403)

    def test_reschedule_return_invalidates_preview(self):
        title = self.schedule()
        request = self.confirmation()
        self.finish_return()
        self.client.post(self.change,request)
        self.assertFalse(title.reschedules.exists())

    def test_rescheduled_partial_shows_only_principal_outstanding_in_exports(self):
        from io import BytesIO
        from zipfile import ZipFile
        from apps.finance.models import FinancialAccount
        title = self.schedule()
        today = self.sale.date
        bank = FinancialAccount.objects.create(company_id=2,name='Agro',kind='BANK',opening_date=today)
        self.client.post(self.url,dict(action='receive',sales_company=2,key=uuid4(),revision=0,date=self.later,
                         principal=10,actual=10,interest=0,discount=0,account=bank.pk,receipt_number=1))
        self.proposal.update(revision=1)
        self.client.post(self.change,self.confirmation())
        self.assertEqual(title.reschedules.get().balances,['25.00','65.00'])
        url = reverse('agro_receivables')
        query = dict(mode='due',shift='extended',end=self.later)
        page = self.client.get(url,query)
        self.assertEqual(page.context['total'],25)
        self.assertContains(page,'+7 dias')
        self.assertEqual(self.client.get(url,dict(query,shift='earlier')).context['total'],0)
        with ZipFile(BytesIO(self.client.get(url,dict(query,export='xlsx')).content)) as book:
            sheet = book.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'Original', sheet)
            self.assertIn(b'parcela 1/2', sheet)
            self.assertNotIn(b'parcela 2/2',sheet)
        self.assertTrue(self.client.get(url,dict(query,export='pdf')).content.startswith(b'%PDF'))

    def test_reschedule_expiry_and_migration_preserves_history(self):
        from importlib import import_module
        from unittest.mock import patch
        from django.db import connection, transaction, DatabaseError
        title = self.schedule()
        with patch('django.core.signing.time.time', return_value=1700000000):
            old = self.confirmation()
        self.client.post(self.change,old)
        self.assertFalse(title.reschedules.exists())
        self.client.post(self.change,self.confirmation())
        migration = import_module('apps.finance.migrations.0021_receipt_reschedule').Migration
        with self.assertRaisesRegex(DatabaseError,'Cannot remove receipt reschedule history'), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(migration.operations[-1].reverse_sql)
        self.assertEqual(title.reschedules.count(),1)

    def batch_data(self, single=False):
        from apps.finance.models import FinancialAccount
        self.title = self.schedule(single=single)
        self.bank = FinancialAccount.objects.create(company_id=2, name='Agro', kind='BANK',
                                                    opening_date=self.sale.date)
        self.batch = reverse('agro_batch_receipts')
        self.agenda = reverse('agro_receivables') + '?mode=due'
        lines = self.client.get(self.agenda).context['page']
        return dict(sales_company=2, date=self.sale.date, account=self.bank.pk,
                    item=[line.selection for line in lines])

    def batch_confirm(self, data, total=100):
        preview = self.client.post(self.batch, data)
        self.assertEqual(preview.status_code,200)
        self.assertEqual(preview.context['total'],total)
        return dict(sales_company=2, action='confirm', token=preview.context['token'])

    def test_batch_receipt_multiple_maturities_and_individual_undo(self):
        from apps.finance.models import FinancialEntry
        data = self.batch_data()
        self.assertEqual(len(data['item']),2)
        confirmation = self.batch_confirm(data)
        self.assertFalse(FinancialEntry.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(self.batch,confirmation),self.agenda)
        self.title.refresh_from_db()
        self.assertEqual((self.title.settled,self.title.revision),(100,2))
        self.assertEqual(sorted(FinancialEntry.objects.values_list('amount',flat=True)),[35,65])
        op = self.title.operations.get(receipt_number=2)
        self.client.post(reverse('agro_receive_reverse',args=[self.sale.pk,op.pk]),
                         dict(sales_company=2,date=self.sale.date,reason='Conferência'))
        self.client.post(self.batch,confirmation)
        self.assertEqual(self.client.get(self.agenda).context['total'],65)

    def test_batch_receipt_stale_and_invalid_selections(self):
        from apps.finance.models import FinancialAccount, FinancialEntry
        data = self.batch_data()
        foreign = FinancialAccount.objects.create(company_id=1,name='Outra',kind='BANK',opening_date=self.sale.date)
        for changes in [dict(item=[]), dict(item=data['item']*2), dict(item=['x']), dict(account=foreign.pk)]:
            self.assertRedirects(self.client.post(self.batch,dict(data,**changes)),self.agenda)
        confirmation = self.batch_confirm(data)
        self.assertEqual(self.client.post(self.batch,dict(confirmation,sales_company=1)).status_code,409)
        self.client.post(self.batch,dict(confirmation,token='x'))
        self.assertFalse(FinancialEntry.objects.exists())
        self.client.post(self.change,self.confirmation())
        self.client.post(self.batch,confirmation)
        self.assertFalse(FinancialEntry.objects.exists())

    def test_batch_receipt_transaction_rollback(self):
        from unittest.mock import patch
        from django.core.exceptions import ValidationError
        from apps.finance import services
        from apps.finance.models import FinancialEntry
        confirmation = self.batch_confirm(self.batch_data())
        settle = services.settle
        def fail_second(**kwargs):
            if kwargs['receipt_number'] == 2:
                raise ValidationError('Segunda parcela indisponível.')
            return settle(**kwargs)
        with patch.object(services,'settle',side_effect=fail_second) as mocked:
            self.client.post(self.batch,confirmation)
            self.assertEqual(mocked.call_count,2)
        self.title.refresh_from_db()
        self.assertEqual((self.title.settled,self.title.revision),(0,0))
        self.assertFalse(self.title.operations.exists())
        self.assertFalse(FinancialEntry.objects.exists())

    def test_batch_receipt_future_single_and_access(self):
        from apps.finance.models import FinancialEntry
        data = self.batch_data(single=True)
        confirmation = self.batch_confirm(dict(data,date=self.later))
        UserCompanyAccess.objects.create(company_id=2,user=self.operator,rules={'core.view_finance':True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertNotContains(self.client.get(self.agenda),'Conferir lote')
        self.assertEqual(self.client.post(self.batch,confirmation).status_code,403)
        self.client.force_login(self.actor)
        self.select('2')
        self.client.post(self.batch,confirmation)
        self.assertEqual(FinancialEntry.objects.get().operation.date,self.later)
        self.assertEqual(self.client.get(self.agenda).context['total'],0)
        self.assertEqual(self.client.get(self.url).context['title'].received_total,0)

    def test_batch_receipt_mixed_sales_partial_and_filters(self):
        from apps.finance.models import FinancialEntry
        data = self.batch_data()
        self.client.post(self.url,dict(action='receive',sales_company=2,key=uuid4(),revision=0,
            date=self.sale.date,principal=15,actual=15,interest=0,discount=0,account=self.bank.pk,receipt_number=1))
        second = dict(self.data, key=str(uuid4()))
        second['form-0-quantity'] = '1'
        self.client.post(reverse('agro_manual_new'), second)
        other = Sale.objects.exclude(pk=self.sale.pk).get(company_id=2)
        self.client.post(reverse('agro_manual_detail',args=[other.pk]), self.post)
        other.refresh_from_db()
        self.client.post(reverse('agro_receivable',args=[other.pk]),dict(action='register',sales_company=2,
                         revision=other.revision,due_date=self.sale.date))
        lines = self.client.get(self.agenda,{'mode':'due','end':self.sale.date}).context['page']
        data['item'] = [line.selection for line in lines]
        self.assertEqual(len(data['item']),2)
        confirm = self.batch_confirm(data,120)
        response = self.client.post(self.batch+'?page=1&export=xlsx&end='+str(self.sale.date),confirm)
        self.assertRedirects(response,self.agenda+'&page=1&end='+str(self.sale.date))
        self.assertEqual(sorted(FinancialEntry.objects.values_list('amount',flat=True)),[15,20,100])
        self.assertEqual(self.client.get(self.agenda).context['total'],65)

    def test_agro_statements_and_group_no_cross_company_netting(self):
        from io import BytesIO
        from zipfile import ZipFile
        from decimal import Decimal
        from apps.commissions.models import Payee, AgroPayment, AgroClosing
        from apps.finance.models import FinancialEntry
        self.commission_sale()
        self.receive_agro(100)
        partner = self.plan.rule.partner
        Payee.objects.create(company_id=1,name=partner.name,kind='PARTNER_PROFIT')
        url = reverse('agro_commission_closing',args=[partner.pk])
        snapshot = self.client.get(url).context['summary']
        for mode in ('payment','full','audit'):
            for fmt in ('pdf','xlsx'):
                response = self.client.get(url,dict(export=fmt,report_type=mode,parts='on'))
                self.assertEqual(response.status_code,200)
                if fmt == 'pdf':
                    self.assertTrue(response.content.startswith(b'%PDF'))
                else:
                    with ZipFile(BytesIO(response.content)) as book:
                        self.assertIn(b'FF14532D',book.read('xl/styles.xml'))
                        self.assertIn(b'12345678000299',book.read('xl/worksheets/sheet1.xml'))
        self.select('group')
        groups = self.client.get(reverse('group_commissions')).context['groups']
        self.assertEqual(groups[0][1][0][2],0)
        self.assertEqual(groups[1][1][0][2],Decimal(snapshot['balance']))
        self.assertGreater(groups[1][1][0][2],0)
        self.assertNotEqual(self.client.get(url,{'export':'pdf'}).status_code,200)
        self.assertFalse(AgroPayment.objects.exists())
        self.assertFalse(AgroClosing.objects.exists())
        self.assertEqual(FinancialEntry.objects.count(),1)

    def test_agro_forecast_does_not_release_unreceived_principal(self):
        from decimal import Decimal
        from apps.commissions.agro_closing import calculate
        from apps.commissions.agro_statements import project
        self.commission_sale()
        self.receive_agro(40)
        partner = self.plan.rule.partner
        month = self.sale.date.replace(day=1)
        summary = calculate(partner,month)
        report = project(partner,month,summary,None,'full',{'parts':'on'})
        sections = {section.title:section for section in report[2]}
        due, predicted = sections['Previsão mensal'].rows[0][-2:]
        self.assertEqual(due,60)
        self.assertEqual(predicted + Decimal(summary['balance']),self.sale.commission)
        self.assertEqual(sections['Parcelas em aberto'].rows[0][-1],predicted)
        self.assertEqual(calculate(partner,month),summary)

    def test_dashboard_company(self):
        from decimal import Decimal
        from apps.core.models import DashboardPreference
        from apps.finance.models import FinancialAccount
        from django.utils import timezone

        page, api = reverse('dashboard'), reverse('dashboard_api')
        order, evolution = reverse('dashboard_order'), reverse('report_evolution')
        self.assertContains(self.client.get(reverse('company_context')), 'Dashboard da MVet Agro')
        self.assertEqual(self.client.get(api).json()['sales']['count'], 0)
        for owner, amount in ((1, 130), (2, 70)):
            FinancialAccount.objects.create(company_id=owner, name='Banco', kind='BANK',
                                            opening_balance=amount, opening_date=timezone.localdate())
        self.data['products_amount'] = '15'
        self.create()
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        result = self.client.get(page)
        self.assertContains(result, 'MVet Agro')
        self.assertContains(result, reverse('agro_sales_report'))
        self.assertEqual(result.context['stock'], 10)
        self.assertEqual(result.context['cash_today'], 70)
        self.assertEqual(result.context['totals']['revenue'], 15)
        self.assertLess(result.context['totals']['contribution'], 0)
        self.assertEqual(result.context['dre']['sales']['revenue'], 15)
        response = self.client.get(api, {'period':'month','channel':self.data['channel']}).json()
        self.assertEqual(Decimal(response['sales']['revenue']),15)
        self.assertEqual([row['id'] for row in response['channels']], [self.data['channel']])
        self.assertEqual(self.client.get(evolution).context['analysis']['current']['revenue'],15)
        from io import BytesIO
        from zipfile import ZipFile
        export = reverse('report_export',args=['dashboard','xlsx'])
        with ZipFile(BytesIO(self.client.get(export).content)) as book:
            sheet = book.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'Loja Agro',sheet)
            self.assertIn(b'12345678000299',sheet)
            self.assertNotIn(b'Canal teste',sheet)
            self.assertIn(b'FF14532D',book.read('xl/styles.xml'))
        self.assertTrue(self.client.get(reverse('report_export',args=['dashboard','pdf'])).content.startswith(b'%PDF'))
        sales_export = reverse('report_export', args=['sales','xlsx'])
        self.assertEqual(self.client.get(sales_export, {'report_owner':1}).status_code,409)
        self.assertEqual(self.client.get(sales_export, {'channel':self.channel.pk, 'period':'month'}).status_code,400)
        with ZipFile(BytesIO(self.client.get(sales_export, {'report_owner':2, 'period':'month'}).content)) as book:
            self.assertIn(b'12345678000299', book.read('xl/worksheets/sheet1.xml'))
        self.assertEqual(self.client.get(export,{'period':'month','channel':self.channel.pk}).status_code,400)
        for url in (page, api, evolution):
            self.assertEqual(self.client.get(url, {'period':'month','channel':self.channel.pk}).status_code,400)
        def save(company, key):
            return self.client.post(order, {'company':company,'order':[key]}, content_type='application/json')
        self.assertEqual(save('2','stock').status_code,200)
        self.select('1')
        self.assertEqual(save('2','cash').status_code,409)
        self.assertEqual(save('1','cash').status_code,200)
        primary = self.client.get(page).context
        self.assertEqual(primary['card_order'],['cash'])
        self.assertEqual(primary['totals']['count'],0)
        self.assertEqual(primary['cash_today'],130)
        self.assertEqual(self.client.get(api, {'period':'month','channel':self.data['channel']}).status_code,400)
        self.select('2')
        self.assertEqual(self.client.get(page).context['card_order'],['stock'])
        self.assertEqual(DashboardPreference.objects.filter(user=self.actor).count(),2)
        self.select('group')
        self.assertEqual(save('2','cash').status_code,403)

    def test_dashboard_restricted_profile(self):
        grant = UserCompanyAccess.objects.create(user=self.operator,company_id=2,
                                                 rules={'core.view_dashboard':True})
        self.client.force_login(self.operator)
        self.select('2')
        page = self.client.get(reverse('dashboard'))
        self.assertContains(page, 'Dashboard gerencial')
        for key in ('stock','dre','cash_today','purchases'):
            self.assertNotIn(key,page.context)
        for url in ('dashboard_api', 'report_evolution'):
            reply = self.client.get(reverse(url))
            metrics = reply.json()['sales'] if url == 'dashboard_api' else reply.context['analysis']['current']
            self.assertFalse({'cmv','contribution','margin'} & metrics.keys())
        grant.active=False
        grant.save()
        self.assertEqual(self.client.get(reverse('dashboard_api')).status_code,403)

    def test_agro_register_permissions(self):
        self.create()
        detail = reverse('sale_detail', args=[self.sale.pk])
        api = reverse('sale_result', args=[self.sale.pk])
        listing = reverse('sales')
        self.assertEqual(self.client.get(api).json()['status'], 'DRAFT')
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        self.assertContains(self.client.get(detail), 'CMV efetivo')
        access = UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
            rules={'core.view_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertContains(self.client.get(listing, dict(source='manual', q=self.product.sku)), detail)
        self.assertNotContains(self.client.get(listing, dict(source='bling')), detail)
        response = self.client.get(detail)
        self.assertContains(response, self.detail)
        self.assertNotContains(response, 'CMV efetivo')
        self.assertNotContains(response, 'Contribuição R$')
        self.assertEqual(self.client.get(api).status_code, 403)
        access.rules['core.view_margins'] = True
        access.save()
        self.assertNotIn('cmv', self.client.get(api).json())
        self.assertContains(self.client.get(detail), 'Contribuição R$')
        access.rules['core.view_sales'] = False
        access.save()
        for path in (listing, detail, api):
            self.assertEqual(self.client.get(path).status_code, 403)

    def cancelled_agro(self):
        self.sale.refresh_from_db()
        self.assertRedirects(self.client.post(self.detail, dict(self.post, action='cancel',
            reason='Cancelamento incorreto', revision=self.sale.revision)), self.detail)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'CANCELLED')
        return reverse('sale_recover', args=[self.sale.pk]), dict(sales_company='2', key=uuid4(),
            reason='Corrigir taxa', fees='5.00', revision=self.sale.revision)

    def test_agro_recovery_commission_and_replay(self):
        from decimal import Decimal
        from apps.commissions.models import AgroPlan
        config = dict(previous=0, name='Parceiro Agro', percent='10', basis='PROFIT', sales_company='2')
        self.client.post(reverse('agro_commission_channel', args=[self.data['channel']]), config)
        self.create()
        self.client.post(self.detail, self.post)
        url, data = self.cancelled_agro()
        snapshot = self.sale.date, self.sale.cmv, self.sale.tax_amount
        plan = AgroPlan.objects.get()
        detail = reverse('sale_detail', args=[self.sale.pk])
        self.assertContains(self.client.get(detail), url)
        self.assertContains(self.client.get(url), 'sales_company')
        count = StockMovement.objects.count()
        for _ in range(2):
            self.assertRedirects(self.client.post(url, data), detail)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'CONFIRMED')
        self.assertEqual(snapshot, (self.sale.date, self.sale.cmv, self.sale.tax_amount))
        self.assertEqual(self.sale.commission, plan.original - Decimal('0.50'))
        self.assertEqual(self.sale.recoveries.get().company_id, 2)
        self.assertEqual(StockMovement.objects.count(), count + 1)
        self.assertEqual(StockBalance.objects.get(company_id=1).quantity, 10)
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 1)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertContains(self.client.get(detail), 'Cancelamento incorreto')
        self.assertContains(self.client.post(url, dict(data, fees='6')), 'outros dados')
        self.cancelled_agro()
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 3)

    def test_agro_recovery_finance_and_access(self):
        self.commission_sale()
        url, data = self.cancelled_agro()
        count = StockMovement.objects.count()
        self.assertContains(self.client.post(url, data), 'financeiro histórico')
        self.assertContains(self.client.post(url, dict(data, revision=1)), 'A venda mudou')
        self.assertEqual(self.client.post(url, dict(data, sales_company='1')).status_code, 403)
        self.select('1')
        self.assertEqual(self.client.get(url).status_code, 404)
        self.select('group')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
            rules={'core.view_sales': True, 'core.operate_sales': True, 'core.cancel_sales': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertFalse(self.sale.recoveries.exists())
        self.assertEqual(StockMovement.objects.count(), count)
        self.assertEqual(FinancialTitle.objects.get().status, 'CANCELLED')

    def test_agro_recovery_rollback(self):
        from unittest.mock import patch
        from django.core.exceptions import ValidationError
        self.create()
        self.client.post(self.detail, self.post)
        url, data = self.cancelled_agro()
        count = StockMovement.objects.count()
        with patch('apps.commissions.agro.refresh', side_effect=ValidationError('Falha simulada')):
            self.assertContains(self.client.post(url, data), 'Falha simulada')
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'CANCELLED')
        self.assertFalse(self.sale.recoveries.exists())
        self.assertEqual(StockMovement.objects.count(), count)
        self.assertEqual(StockBalance.objects.get(company_id=2).quantity, 3)
        self.assertRedirects(self.client.post(url, data), reverse('sale_detail', args=[self.sale.pk]))

    def commercial_data(self, **changes):
        from .corrections import FIELDS
        self.sale.refresh_from_db()
        self.correct_url = reverse('sale_correct', args=[self.sale.pk])
        self.register = reverse('sale_detail', args=[self.sale.pk])
        data = {field: getattr(self.sale, field) for field in FIELDS}
        data.update(sales_company='2', key=uuid4(), revision=self.sale.revision, reason='Ajuste comercial',
                    channel=self.sale.channel_id, location=self.sale.location_id, tax_mode='keep')
        data.update(changes)
        return data

    def test_agro_commercial_result(self):
        from decimal import Decimal
        from django.db import connection
        self.create()
        self.client.post(self.detail, self.post)
        data = self.commercial_data(products_amount=150, discount=20, shipping_received=10,
            shipping_paid=3, fees=2, difal=4, commission=5, other_costs=1, tax_mode='rate', tax_rate='10')
        count = StockMovement.objects.count()
        day = self.sale.date
        self.assertContains(self.client.get(self.register), self.correct_url)
        for _ in range(2):
            self.assertRedirects(self.client.post(self.correct_url, data), self.register)
        connection.check_constraints()
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.date, self.sale.revenue, self.sale.tax_amount, self.sale.contribution),
                         (day, 140, 14, 88))
        self.assertEqual(self.sale.corrections.count(), 1)
        self.assertContains(self.client.get(self.register), 'Ajuste comercial')
        self.assertEqual(StockMovement.objects.count(), count)
        self.assertFalse(FinancialTitle.objects.exists())
        result = self.client.get(reverse('sale_result', args=[self.sale.pk])).json()
        self.assertEqual(Decimal(result['contribution']), self.sale.contribution)
        page = self.client.get(reverse('dashboard'))
        self.assertEqual(page.context['totals']['revenue'], 140)
        self.assertEqual(page.context['dre']['sales']['revenue'], 140)
        report = self.client.get(reverse('agro_sales_report'))
        self.assertEqual(report.context['totals']['contribution'], self.sale.contribution)
        self.assertContains(report, self.register)
        row = self.finish_return(amount=50)
        self.assertEqual(self.sale.tax_amount, 9)
        self.undo_return(row)
        self.assertEqual(self.sale.tax_amount, 14)
        self.assertEqual(self.sale.tax_snapshot['correction_mode'], 'rate')

    def test_agro_correction_relocate_recover_return(self):
        from apps.inventory.models import StockLocation
        self.create()
        self.client.post(self.detail, self.post)
        other = StockLocation.objects.create(name='Full Agro')
        stock = StockBalance.objects.create(company_id=2, location=other, product=self.product,
            quantity=4, value=32, average_cost=8)
        channel = SalesChannel.objects.create(company_id=2, name='Segundo canal')
        data = self.commercial_data(channel=channel.pk, location=other.pk, tax_mode='amount',
                                    corrected_tax_amount='12')
        issue = self.sale.stock_operation_id
        count = StockMovement.objects.count()
        for _ in range(2):
            self.assertRedirects(self.client.post(self.correct_url, data), self.register)
        self.sale.refresh_from_db()
        self.assertEqual(StockMovement.objects.count(), count + 2)
        self.assertEqual(self.sale.stock_operation.reversal_of.reversal_of_id, issue)
        self.assertEqual((self.sale.channel_id, self.sale.location_id, self.sale.cmv), (channel.pk, other.pk, 20))
        self.balance.refresh_from_db()
        stock.refresh_from_db()
        self.assertEqual((self.balance.quantity, stock.quantity), (3, 2))
        url, post = self.cancelled_agro()
        self.assertRedirects(self.client.post(url, post), self.register)
        row = self.finish_return(manual_tax=4)
        stock.refresh_from_db()
        self.assertEqual((self.sale.tax_amount, stock.quantity), (8, 3))
        blocked = self.commercial_data(fees=7)
        self.assertContains(self.client.post(self.correct_url, blocked), 'devolução parcial')
        self.undo_return(row)
        stock.refresh_from_db()
        self.assertEqual((self.sale.tax_amount, stock.quantity), (12, 2))
        self.assertEqual(StockBalance.objects.get(company_id=1).quantity, 10)

    def test_agro_correction_with_receivable(self):
        from decimal import Decimal
        from apps.finance.models import FinancialEntry
        self.commission_sale()
        self.receive_agro(50)
        title = FinancialTitle.objects.values().get()
        count = FinancialEntry.objects.count()
        data = self.commercial_data(products_amount=101)
        self.assertContains(self.client.post(self.correct_url, data), 'recebível histórico')
        self.assertContains(self.client.post(self.correct_url, self.commercial_data(commission=99)),
                            'regra do parceiro')
        data = self.commercial_data(fees=10)
        for _ in range(2):
            self.assertRedirects(self.client.post(self.correct_url, data), self.register)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission, Decimal('6.00'))
        self.assertEqual(FinancialTitle.objects.values().get(), title)
        self.assertEqual(FinancialEntry.objects.count(), count)
        self.assertEqual(self.sale.corrections.count(), 1)

    def test_agro_correction_access(self):
        self.create()
        self.client.post(self.detail, self.post)
        data = self.commercial_data(fees=8)
        self.assertEqual(self.client.post(self.correct_url, dict(data, sales_company=1)).status_code, 403)
        self.assertNotContains(self.client.get(self.correct_url), self.channel.name)
        self.assertEqual(self.client.post(self.correct_url, dict(data, channel=self.channel.pk)).status_code, 200)
        cost = reverse('sale_correct_cost', args=[self.sale.pk])
        for selection, code in [('group', 403), ('1', 404)]:
            self.select(selection)
            for url in (self.correct_url, cost):
                self.assertEqual(self.client.get(url).status_code, code)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, active=True,
            rules={'core.view_sales': True, 'core.operate_sales': True, 'core.view_costs': True})
        self.client.force_login(self.operator)
        self.select('2')
        for url in (self.correct_url, cost):
            self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertFalse(self.sale.corrections.exists())

    def test_agro_corrected_refund_cycle(self):
        from apps.finance.models import FinancialEntry
        self.commission_sale()
        data = self.commercial_data(fees=5, tax_mode='rate', tax_rate='12')
        self.assertRedirects(self.client.post(self.correct_url, data), self.register)
        self.receive_agro(80)
        self.refund_after_receipt()
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.tax_amount, self.sale.effective_cmv, self.sale.commission), (12, 20, 6))
        self.assertEqual(sum(FinancialEntry.objects.values_list('amount', flat=True)), 80)

    def test_agro_commission_correction_product_base(self):
        config = dict(previous=0, name='Comercial', percent='10', basis='PRODUCTS', sales_company='2')
        self.client.post(reverse('agro_commission_channel', args=[self.data['channel']]), config)
        self.create()
        self.client.post(self.detail, self.post)
        data = self.commercial_data(discount=10, shipping_received=4)
        self.assertRedirects(self.client.post(self.correct_url, data), self.register)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.commission, self.sale.revenue), (9, 94))
        self.assertFalse(FinancialTitle.objects.exists())

    def test_agro_relocation_rollback_and_conflicting_replay(self):
        from unittest.mock import patch
        from django.core.exceptions import ValidationError
        from apps.inventory.models import StockLocation
        self.create()
        self.client.post(self.detail, self.post)
        other = StockLocation.objects.create(name='Depósito B')
        data = self.commercial_data(location=other.pk, fees=9)
        count = StockMovement.objects.count()
        self.assertContains(self.client.post(self.correct_url, data), 'sem custo de referência')
        self.assertEqual(StockMovement.objects.count(), count)
        StockBalance.objects.create(company_id=2, location=other, product=self.product,
                                    quantity=3, value=24, average_cost=8)
        with patch('apps.sales.corrections.audit', side_effect=ValidationError('Falha de auditoria')):
            self.assertContains(self.client.post(self.correct_url, data), 'Falha de auditoria')
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.location_id, self.location.pk)
        self.assertEqual(StockMovement.objects.count(), count)
        self.assertFalse(self.sale.corrections.exists())
        self.assertRedirects(self.client.post(self.correct_url, data), self.register)
        self.assertContains(self.client.post(self.correct_url, dict(data, fees=10)), 'outros dados')
        self.assertEqual(StockMovement.objects.count(), count + 2)

    def test_agro_cost_preview_with_profit_plan(self):
        self.commission_sale()
        url = reverse('sale_correct_cost', args=[self.sale.pk])
        data = {'key': uuid4(), 'revision': self.sale.revision, 'reason': 'Ajustar CMV', 'sales_company': '2',
                f'cost_{self.sale.items.get().pk}': '12'}
        preview = self.client.post(url, data)
        self.assertRedirects(self.client.post(url, dict(data, confirm=1, preview_token=preview.context['preview_token'])),
                             reverse('sale_detail', args=[self.sale.pk]))
        self.sale.refresh_from_db()
        self.assertEqual(preview.context['new_contribution'], self.sale.contribution)

    def register_agro(self, name='Vendedor Agro', percent='10', kind='PARTNER_PROFIT', **options):
        from apps.commissions.models import AgroPartner
        self.settings_url = reverse('agro_commission_settings')
        data = dict(sales_company='2', name=name, kind=kind, active='on', percent=percent,
                    revision=0, reason='Cadastro sintético', **options)
        self.assertRedirects(self.client.post(self.settings_url, data), reverse('agro_commissions'))
        return AgroPartner.objects.get(name=name)

    def test_agro_payee_selection_and_schedule(self):
        from decimal import Decimal
        from django.utils import timezone
        from apps.commissions.models import AgroRule
        from apps.commissions.agro import release
        person = self.register_agro()
        rule_url = reverse('agro_commission_channel', args=[self.data['channel']])
        self.client.post(rule_url, dict(sales_company='2', previous=0, name='Canal', percent=5, basis='PRODUCTS'))
        channel = AgroRule.objects.get()
        day = timezone.localdate()
        self.data.update(agro_partner=person.pk, **{'terms-TOTAL_FORMS': 2, 'terms-INITIAL_FORMS': 0,
            'terms-0-due_date': day, 'terms-0-amount': 20, 'terms-1-due_date': day, 'terms-1-amount': 80})
        self.assertContains(self.client.get(self.url), 'Comissionado da Agro')
        self.create()
        edit = reverse('agro_manual_edit', args=[self.sale.pk])
        self.assertEqual(self.client.get(edit).context['form']['agro_partner'].value(), person.pk)
        for _ in range(2):
            self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        self.sale.refresh_from_db()
        rule = self.sale.agro_plan.rule
        self.assertEqual((rule.partner, rule.source, self.sale.commission), (person, 'PAYEE', 7))
        self.assertEqual(release(self.sale, Decimal('20'), rule.basis), Decimal('3.50'))
        self.assertEqual(self.client.get(rule_url).context['form']['previous'].value(), channel.pk)
        self.assertFalse(FinancialTitle.objects.exists())

    def test_agro_channel_inherits_default(self):
        from apps.commissions.models import AgroDefault
        person = self.register_agro(percent='', kind='EMPLOYEE')
        default = {'action': 'default', 'sales_company': 2, 'general-previous': 0,
                   'general-percent': 6, 'general-reason': 'Percentual inicial'}
        self.assertRedirects(self.client.post(self.settings_url, default), reverse('agro_commissions'))
        self.assertContains(self.client.post(self.settings_url, default), 'percentual geral mudou')
        url = reverse('agro_commission_channel', args=[self.data['channel']])
        self.assertRedirects(self.client.post(url, dict(sales_company=2, previous=0, name=person.name,
            inherit='on', basis='PROFIT')), reverse('agro_commissions'))
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.agro_plan.rule.source, self.sale.commission), ('DEFAULT', 6))
        default.update({'general-previous': AgroDefault.objects.get().pk, 'general-percent': 9})
        self.assertRedirects(self.client.post(self.settings_url, default), reverse('agro_commissions'))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission, 6)
        self.assertEqual(self.client.get(reverse('agro_commissions')).context['channels'][0][1].percent, 9)

    def test_agro_fixed_commission_revisions(self):
        from django.utils import timezone
        person = self.register_agro()
        self.data.update(agro_partner=person.pk, agro_fix='on', agro_fixed='13')
        self.create()
        self.client.post(self.detail, self.post)
        self.client.post(reverse('agro_tax_change', args=[self.data['tax_rule']]),
            dict(sales_company='2', effective_from=timezone.localdate(), rate=9, base='REVENUE',
                 reason='Correção', revision=0))
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.tax_amount, self.sale.commission), (9, 13))
        data = self.commercial_data(fees=80)
        self.assertRedirects(self.client.post(self.correct_url, data), self.register)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission, 13)
        self.assertLess(self.sale.contribution, 0)
        self.assertContains(self.client.get(reverse('agro_commission_partner', args=[person.pk])), 'Fixa')

    def test_agro_fixed_zero_and_employee_scope(self):
        from apps.commissions.models import AgroPartner, Payee
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_own_commissions': True})
        person = self.register_agro(user=self.operator.pk)
        Payee.objects.create(name=person.name, user=self.operator)
        AgroPartner.objects.create(name='Outro comissionado')
        self.data.update(agro_partner=person.pk, agro_fixed='0')
        self.assertContains(self.client.post(self.url, self.data), 'Marque a opção')
        self.data['agro_fix'] = 'on'
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.agro_plan.rule.fixed_total, self.sale.commission), (0, 0))
        edit = reverse('agro_commission_edit', args=[person.pk])
        self.assertContains(self.client.post(edit, dict(sales_company=2, kind='EMPLOYEE',
            active='on', revision=1, reason='Troca')), 'Preserve o usuário')
        self.client.force_login(self.operator)
        self.select('2')
        url = reverse('agro_commission_mine')
        page = self.client.get(url, {'partner': 999})
        self.assertContains(page, self.sale.reference)
        self.assertNotContains(page, 'Outro comissionado')
        self.assertNotContains(page, 'Registrar pagamento')
        self.assertNotContains(self.client.get(url, {'q': 'outro'}), self.sale.reference)
        self.assertEqual(self.client.post(url, {}).status_code, 405)
        self.assertEqual(self.client.get(edit).status_code, 403)
        self.assertEqual(self.client.get(reverse('agro_commissions')).status_code, 403)
        grant.rules = {}
        grant.save()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_agro_inactive_and_stale_profile(self):
        person = self.register_agro()
        edit = reverse('agro_commission_edit', args=[person.pk])
        self.data.update(agro_partner=person.pk)
        self.create()
        data = dict(sales_company=2, revision=1, kind='EMPLOYEE', reason='Encerramento')
        self.assertEqual(self.client.post(edit, dict(data, sales_company=1)).status_code, 409)
        self.assertRedirects(self.client.post(edit, data), reverse('agro_commissions'))
        self.assertContains(self.client.post(edit, data), 'Cadastro alterado')
        self.assertContains(self.client.post(self.detail, self.post, follow=True), 'Comissionado inativo')
        self.assertNotContains(self.client.get(self.url), person.name)
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())
        for selection in ('1', 'group'):
            self.select(selection)
            self.assertEqual(self.client.get(edit).status_code, 403)

    def test_agro_unassigned_fixed_is_cost_only(self):
        from apps.commissions.models import AgroPlan, AgroSaleChoice
        from django.db import connection
        self.data.update(agro_fix='on', agro_fixed='3.25')
        self.create()
        self.assertRedirects(self.client.post(self.url, self.data), self.detail)
        self.assertEqual(AgroSaleChoice.objects.count(), 1)
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        self.sale.refresh_from_db()
        connection.check_constraints()
        self.assertEqual(str(self.sale.commission), '3.25')
        self.assertEqual(str(self.sale.contribution), '66.750000')
        self.assertFalse(AgroPlan.objects.exists())
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 1)

    def test_agro_fixed_zero_removed_in_draft_and_no_profit(self):
        from apps.commissions.models import AgroSaleChoice
        from django.db import DatabaseError, transaction
        person = self.register_agro()
        self.data.update(agro_partner=person.pk, agro_fix='on', agro_fixed='0')
        self.create()
        data = dict(self.data, revision=1, fees=90, agro_fixed='')
        data.pop('agro_fix')
        data.update({'form-INITIAL_FORMS': 1, 'extras-INITIAL_FORMS': 1})
        edit = reverse('agro_manual_edit', args=[self.sale.pk])
        self.assertRedirects(self.client.post(edit, data), self.detail)
        self.assertRedirects(self.client.post(self.detail, dict(self.post, revision=2)), self.detail)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.agro_plan.rule.source, self.sale.commission), ('PAYEE', 0))
        self.assertEqual(AgroSaleChoice.objects.count(), 2)
        with self.assertRaises(DatabaseError), transaction.atomic():
            AgroSaleChoice.objects.update(fixed_total=999)
        with self.assertRaises(DatabaseError), transaction.atomic():
            AgroSaleChoice.objects.create(actor=self.actor, sale=self.sale, revision=self.sale.revision)

    def test_agro_individual_zero_overrides_general(self):
        person = self.register_agro(percent='0')
        default = {'action': 'default', 'sales_company': 2, 'general-previous': 0,
                   'general-percent': 6, 'general-reason': 'Percentual inicial'}
        self.client.post(self.settings_url, default)
        self.data.update(agro_partner=person.pk)
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.agro_plan.rule.source, self.sale.commission), ('PAYEE', 0))

    def test_agro_missing_rate_rolls_back(self):
        person = self.register_agro(percent='')
        self.data.update(agro_partner=person.pk)
        self.create()
        response = self.client.post(self.detail, self.post, follow=True)
        self.assertContains(response, 'percentual individual')
        self.assertFalse(StockMovement.objects.filter(company_id=2).exists())
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, 'DRAFT')

    def test_agro_employee_company_required(self):
        from apps.commissions.models import AgroPartner
        UserCompanyAccess.objects.create(user=self.operator, company_id=1, rules={'core.view_own_commissions': True})
        form = dict(sales_company=2, user=self.operator.pk, name='Restrito', active='on',
                    revision=0, percent=4, kind='EMPLOYEE', reason='Teste de vínculo')
        page = self.client.post(reverse('agro_commission_settings'), form)
        self.assertIn('user', page.context['form'].errors)
        self.assertFalse(AgroPartner.objects.exists())

    def test_agro_fixed_partial_and_statement(self):
        from io import BytesIO
        from zipfile import ZipFile
        from decimal import Decimal
        person = self.register_agro()
        self.data.update(agro_partner=person.pk, agro_fix='on', agro_fixed='12')
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        self.receivable = reverse('agro_receivable', args=[self.sale.pk])
        self.client.post(self.receivable, dict(sales_company=2, action='register',
                         revision=self.sale.revision, due_date=self.sale.date))
        self.receive_agro(50)
        self.partner_url = reverse('agro_commission_partner', args=[person.pk])
        self.assertEqual(self.client.get(self.partner_url).context['balance'], 6)
        self.client.post(self.partner_url, dict(sales_company=2, key=uuid4(), action='pay',
            amount=6, reason='Liquidação'))
        self.client.post(reverse('agro_tax_change', args=[self.data['tax_rule']]),
            dict(sales_company=2, effective_from=self.sale.date, rate=9, base='REVENUE',
                 reason='Imposto revisado', revision=0))
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.tax_amount, self.sale.commission), (9, 12))
        url = reverse('agro_commission_closing', args=[person.pk])
        self.assertEqual(Decimal(self.client.get(url).context['summary']['balance']), 0)
        for mode in ('payment', 'full', 'audit'):
            response = self.client.get(url, dict(export='xlsx', report_type=mode))
            with ZipFile(BytesIO(response.content)) as book:
                sheet = b"".join(book.read(name) for name in book.namelist() if name.startswith("xl/worksheets/sheet"))
                self.assertEqual(b'Valor fixo' in sheet, mode == 'audit')
            self.assertTrue(self.client.get(url, dict(export='pdf', report_type=mode)).content.startswith(b'%PDF'))

    def plan_request(self, **values):
        self.sale.refresh_from_db()
        self.adjust_url = reverse('agro_commission_adjust', args=[self.plan.pk])
        self.schedule_url = reverse('agro_commission_schedule', args=[self.plan.pk])
        data = dict(sales_company='2', key=uuid4(), revision=self.plan.contract.revision,
                    sale_revision=self.sale.revision, reason='Condição individual', rate='5')
        return dict(data, **values)

    def commission_terms(self):
        from datetime import timedelta
        from django.utils import timezone
        day = timezone.localdate()
        self.data.update({'terms-TOTAL_FORMS': 2, 'terms-INITIAL_FORMS': 0,
            'terms-0-due_date': day, 'terms-0-amount': 20,
            'terms-1-due_date': day + timedelta(days=5), 'terms-1-amount': 80})
        self.commission_sale()
        return self.plan_request(reason='', **{'terms-TOTAL_FORMS': 2, 'terms-INITIAL_FORMS': 2,
            'terms-0-installment_id': 1, 'terms-0-due_date': day, 'terms-0-amount': 40,
            'terms-1-installment_id': 2, 'terms-1-due_date': day + timedelta(days=30), 'terms-1-amount': 60})

    def test_agro_plan_adjust_paid(self):
        from decimal import Decimal as D
        from django.db import DatabaseError, transaction, connection
        from apps.commissions.models import AgroPayment, AgroRule
        from apps.finance.models import FinancialEntry
        from .models import SaleCorrection
        self.commission_sale()
        self.receive_agro(50)
        self.client.post(self.partner_url, dict(action='pay', key=uuid4(), reason='Pago', amount='3.50', sales_company='2'))
        data = self.plan_request()
        self.assertContains(self.client.get(self.partner_url), self.adjust_url)
        self.assertEqual(self.client.get(self.adjust_url).context['form']['rate'].value(), 10)
        for _ in range(2):
            self.assertRedirects(self.client.post(self.adjust_url, data), self.partner_url)
        connection.check_constraints()
        change = self.plan.revisions.get()
        self.assertEqual((change.before['released'], change.after['released']), ('3.50', '1.75'))
        self.assertEqual(AgroRule.objects.get().percent, 10)
        self.assertEqual(self.plan.contract.percent, 5)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.contribution, D('66.50'))
        self.assertEqual(SaleCorrection.objects.get().after['commission_trigger'], 'PLAN')
        self.assertEqual(self.client.get(self.partner_url).context['balance'], D('-1.75'))
        self.assertEqual(AgroPayment.objects.get().amount, D('3.50'))
        self.assertEqual(FinancialEntry.objects.count(), 1)
        self.assertContains(self.client.get(self.adjust_url), 'Condição individual')
        self.assertContains(self.client.post(self.adjust_url, dict(data, rate=4)), 'outros dados')
        self.assertContains(self.client.post(self.adjust_url, dict(data, key=uuid4())), 'Reabra a página')
        with self.assertRaises(DatabaseError), transaction.atomic():
            self.plan.revisions.update(reason='Forçar alteração')
        self.receive_agro(50)
        self.assertEqual(self.client.get(self.partner_url).context['balance'], 0)
        self.assertEqual(AgroPayment.objects.count(), 1)

    def test_agro_plan_schedule_cutoff(self):
        from datetime import timedelta, datetime, time
        from decimal import Decimal as D
        from unittest.mock import patch
        from django.utils import timezone
        from apps.commissions.agro_closing import calculate
        from apps.commissions.agro_statements import forecast
        from apps.commissions.models import AgroClosing
        from .models import SaleCorrection
        data = self.commission_terms()
        self.receive_agro(10)
        old_title = FinancialTitle.objects.values().get()
        partner = self.plan.rule.partner
        route = reverse('agro_commission_closing', args=[partner.pk])
        month = self.sale.date.replace(day=1)
        following = (month + timedelta(days=32)).replace(day=1)
        original = calculate(partner, month)
        self.assertEqual(original['balance'], '1.75')
        self.assertContains(self.client.get(self.schedule_url), 'terms-0-amount')
        later = timezone.make_aware(datetime.combine(following, time(12)))
        with patch('django.utils.timezone.now', return_value=later):
            self.client.force_login(self.actor)
            self.select('2')
            self.client.post(route, dict(month=month.strftime('%Y-%m'), sales_company='2'))
            for _ in range(2):
                self.assertRedirects(self.client.post(self.schedule_url, data), self.partner_url)
            self.assertEqual(self.plan.revisions.get().reason, 'Cronograma de comissão atualizado.')
            self.assertEqual(self.client.get(self.partner_url).context['balance'], D('0.88'))
            self.assertEqual(calculate(partner, following)['negative'], '-0.87')
            self.assertEqual(calculate(partner, month), dict(original, end=str(following-timedelta(days=1))))
            self.assertEqual(AgroClosing.objects.get().snapshot['balance'], '1.75')
            prior = list(forecast(partner, following-timedelta(days=1), True))[1].rows
            current = list(forecast(partner, following, True))[1].rows
            self.assertEqual([p[-2] for p in prior], [10, 80])
            self.assertEqual([p[-2] for p in current], [30, 60])
            self.assertEqual(sum(p[-1] for p in current), D('6.12'))
            self.assertFalse(SaleCorrection.objects.exists())
            self.assertEqual(FinancialTitle.objects.values().get(), old_title)
            self.assertContains(self.client.post(self.schedule_url, dict(data, key=uuid4())), 'Reabra a página')
            self.assertRedirects(self.client.post(self.adjust_url, self.plan_request(rate=20)), self.partner_url)
            self.assertEqual(self.plan.contract.terms[0]['amount'], '40.00')
            self.assertEqual(self.sale.commission_installments[0]['amount'], '20.00')
            self.assertEqual(self.client.get(self.partner_url).context['balance'], D('1.75'))

    def test_agro_plan_schedule_guards(self):
        from datetime import timedelta
        data = self.commission_terms()
        for changes, message in [
                ({'terms-1-installment_id': 1}, 'numeração original'),
                ({'terms-0-amount': 30}, 'devem somar'),
                ({'terms-0-due_date': self.sale.date - timedelta(days=1)}, 'anterior à venda'),
                ({'terms-0-due_date': self.sale.date + timedelta(days=40)}, 'ordem cronológica')]:
            self.assertContains(self.client.post(self.schedule_url, dict(data, **changes)), message)
        self.receive_agro(10)
        self.receive_agro(30, days=1)
        self.assertContains(self.client.post(self.schedule_url, data), 'já recebido ou reservado')
        self.assertFalse(self.plan.revisions.exists())
        self.assertEqual(self.client.get(self.partner_url).context['balance'], 1.75)
        dates = dict(data, **{'terms-0-amount': 20, 'terms-1-amount': 80})
        self.assertRedirects(self.client.post(self.schedule_url, dates), self.partner_url)
        self.assertFalse(self.plan.contract.adjusted)

    def test_agro_plan_fixed_tax_return_and_revert(self):
        from decimal import Decimal as D
        self.commission_sale()
        data = self.plan_request(override_total=0)
        self.assertRedirects(self.client.post(self.adjust_url, data), self.partner_url)
        self.client.post(reverse('agro_tax_change', args=[self.data['tax_rule']]),
            dict(sales_company='2', effective_from=self.sale.date, rate=9, base='REVENUE',
                 reason='Revisão', revision=0))
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.tax_amount, self.sale.commission), (9, 0))
        row = self.finish_return()
        self.assertEqual(self.sale.commission, 0)
        self.undo_return(row)
        self.assertEqual(self.sale.commission, 0)
        self.assertRedirects(self.client.post(self.adjust_url, self.plan_request(rate=20)), self.partner_url)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission, D('13.60'))
        data = self.commercial_data(fees=10)
        self.assertRedirects(self.client.post(self.correct_url, data), self.register)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission, D('11.60'))

    def test_agro_plan_history_check(self):
        from unittest.mock import patch
        from decimal import Decimal
        from apps.core.models import AuditLog
        from apps.commissions.models import AgroPartner
        from apps.finance.models import FinancialOperation
        from .models import SaleCorrection
        self.commission_sale()
        self.receive_agro(50)
        check = reverse('agro_commission_check_history')
        self.assertContains(self.client.get(reverse('agro_commissions')), check)
        self.assertEqual(self.client.get(check).status_code, 405)
        data = dict(sales_company=2)
        other = AgroPartner.objects.create(name='Outro')
        self.assertEqual(self.client.post(check, dict(data, partner=other.pk)).context['count'], 0)
        self.assertEqual(self.client.post(check, data).context['automatic'], 1)
        with patch('apps.commissions.agro.calculate', return_value=Decimal('3.00')):
            page = self.client.post(check, dict(data, partner=self.plan.rule.partner_id))
            self.assertContains(page, 'Comissão na venda')
            self.assertContains(page, 'Liberação por recebimento')
        self.assertFalse(SaleCorrection.objects.exists())
        self.assertEqual(AuditLog.objects.filter(operation='agro_commission_history_check').count(), 2)
        data_adjust = self.plan_request(override_total=0)
        self.assertRedirects(self.client.post(self.adjust_url, data_adjust), self.partner_url)
        page = self.client.post(check, data)
        self.assertEqual(len(page.context['fixed']), 1)
        self.assertFalse(page.context['findings'])
        self.assertEqual(FinancialOperation.objects.count(), 1)
        self.assertEqual(StockMovement.objects.filter(company_id=2).count(), 1)

    def test_agro_plan_permissions_rollback_cancel(self):
        from unittest.mock import patch
        from django.core.exceptions import ValidationError
        from .models import SaleCorrection
        self.commission_sale('PRODUCTS')
        data = self.plan_request()
        check = reverse('agro_commission_check_history')
        for url in (self.adjust_url, self.schedule_url, check):
            self.assertEqual(self.client.post(url, dict(data, sales_company=1)).status_code, 409)
        with patch('apps.commissions.agro_contracts.audit', side_effect=ValidationError('Auditoria indisponível')):
            self.assertContains(self.client.post(self.adjust_url, data), 'Auditoria indisponível')
        self.assertFalse(self.plan.revisions.exists())
        self.assertFalse(SaleCorrection.objects.exists())
        self.client.post(self.detail, dict(self.post, revision=2, action='cancel', reason='Teste'))
        self.assertContains(self.client.post(self.adjust_url, data), 'plano alterado ou cancelado')
        for selection in ('1', 'group'):
            self.select(selection)
            for url in (self.adjust_url, self.schedule_url, check):
                self.assertEqual(self.client.post(url, data).status_code, 403)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, rules={'core.manage_commissions': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.post(check, dict(sales_company=2)).status_code, 403)
        self.assertFalse(self.plan.revisions.exists())

    def test_agro_plan_revision_exports_and_cmv(self):
        from io import BytesIO
        from zipfile import ZipFile
        from decimal import Decimal
        self.commission_sale()
        data = self.plan_request(rate=20)
        self.assertRedirects(self.client.post(self.adjust_url, data), self.partner_url)
        self.sale.refresh_from_db()
        cost = reverse('sale_correct_cost', args=[self.sale.pk])
        change = dict(key=uuid4(), revision=self.sale.revision, reason='Custo real', sales_company='2',
                      **{f'cost_{self.sale.items.get().pk}': '12'})
        preview = self.client.post(cost, change)
        self.assertEqual(self.client.post(cost, dict(change, confirm=1,
            preview_token=preview.context['preview_token'])).status_code, 302)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission, Decimal('13.20'))
        self.assertEqual(self.sale.contribution, preview.context['new_contribution'])
        self.receive_agro(50)
        url = reverse('agro_commission_closing', args=[self.plan.rule.partner_id])
        self.assertEqual(self.client.get(url).context['summary']['balance'], '6.60')
        for mode in ('payment', 'full', 'audit'):
            response = self.client.get(url, dict(export='xlsx', report_type=mode))
            with ZipFile(BytesIO(response.content)) as book:
                sheets = b''.join(book.read(name) for name in book.namelist() if name.startswith('xl/worksheets/sheet'))
                from html import unescape
                self.assertEqual('Revisões do plano' in unescape(sheets.decode()), mode == 'audit')
                self.assertNotIn('Condição individual'.encode(), sheets)
            self.assertTrue(self.client.get(url, dict(export='pdf', report_type=mode)).content.startswith(b'%PDF'))

    def test_agro_plan_products_schedule_does_not_change_rate_or_receipts(self):
        from datetime import timedelta
        self.commission_sale('PRODUCTS')
        self.receive_agro(50)
        data = self.plan_request(rate='12.5')
        self.assertRedirects(self.client.post(self.adjust_url, data), self.partner_url)
        data = self.plan_request(reason='', **{'terms-TOTAL_FORMS': 1, 'terms-INITIAL_FORMS': 1,
            'terms-0-installment_id': 1, 'terms-0-due_date': self.sale.date+timedelta(days=15), 'terms-0-amount': 100})
        self.assertRedirects(self.client.post(self.schedule_url, data), self.partner_url)
        self.assertEqual(self.client.get(self.partner_url).context['balance'], 6.25)
        self.assertEqual(FinancialTitle.objects.get().settled, 50)
        self.assertEqual(self.plan.contract.percent, 12.5)
        self.assertEqual(self.plan.contract.revision, 2)
        response = self.client.post(reverse('agro_commission_check_history'), dict(sales_company=2))
        self.assertEqual(response.context['count'], 0)

    def commission_payable(self, received=100):
        from apps.finance.models import FinancialAccount
        self.commission_sale()
        self.receive_agro(received)
        self.bank = FinancialAccount.objects.get(company_id=2)
        self.link_url = reverse('agro_commission_link_title', args=[self.plan.rule.partner_id])
        key = uuid4()
        self.assertEqual(self.client.post(reverse('agro_title_new'), dict(company=2,
            direction='PAY', description='Comissão consolidada', date=self.sale.date, due_date=self.sale.date,
            amount='50', category='ACCRUED_COMMISSION', account=self.bank.pk, key=key)).status_code, 302)
        self.bill = FinancialTitle.objects.get(key=key)
        self.bill_url = reverse('agro_payment', args=[self.bill.pk])
        self.binding = dict(sales_company=2, title=f'{self.bill.pk}:0', reason='Apuração conferida', confirmed='on')

    def bind_commission(self):
        self.assertContains(self.client.get(self.partner_url), self.link_url)
        self.assertContains(self.client.get(self.link_url), 'Comissão consolidada')
        self.assertRedirects(self.client.post(self.link_url, self.binding), self.partner_url)
        self.bill.refresh_from_db()

    def commission_settlement(self, amount, **values):
        self.bill.refresh_from_db()
        return dict(dict(company=2, key=uuid4(), revision=self.bill.revision, date=self.sale.date,
            account=self.bank.pk, principal=amount, actual=amount, interest=0, discount=0), **values)

    def test_agro_linked_title_payment_revision_and_reversal(self):
        from decimal import Decimal as D
        from apps.commissions.models import AgroPayment, Payment
        from apps.finance.models import FinancialEntry
        from apps.reporting.selectors import dre
        self.commission_payable()
        period = dict(start=self.sale.date, end=self.sale.date)
        result = lambda: dre(period, company_id=2)['result']
        before = result()
        self.bind_commission()
        self.assertEqual(self.bill.amount, 7)
        self.client.post(self.partner_url, dict(sales_company=2, key=uuid4(), action='pay', amount=1, reason='PIX'))
        self.assertFalse(AgroPayment.objects.exists())
        post = self.commission_settlement(3)
        for _ in range(2):
            self.assertRedirects(self.client.post(self.bill_url, post), self.bill_url)
        self.assertEqual(result(), before)
        first = AgroPayment.objects.get()
        self.assertEqual(first.title_operation.entries.get().amount, -3)
        self.client.post(self.partner_url, dict(action='undo', key=uuid4(), reverse_id=first.pk,
                                               reason='Duplicado', sales_company=2))
        self.assertEqual(AgroPayment.objects.count(), 1)
        self.client.post(reverse('agro_tax_change', args=[self.data['tax_rule']]),
            dict(sales_company=2, effective_from=self.sale.date, rate=9, base='REVENUE', reason='Imposto', revision=0))
        self.bill.refresh_from_db()
        self.assertEqual((self.bill.amount, self.bill.settled, self.bill.remaining), (D('6.80'), 3, D('3.80')))
        self.assertEqual(result(), before - D('1.80'))
        self.assertRedirects(self.client.post(self.bill_url, self.commission_settlement('3.80')), self.bill_url)
        last = AgroPayment.objects.latest('pk')
        data = self.plan_request(rate=5)
        self.assertRedirects(self.client.post(self.adjust_url, data), self.partner_url)
        self.assertEqual(self.client.get(self.partner_url).context['balance'], D('-3.40'))
        undo = reverse('agro_payment_reverse', args=[self.bill.pk, last.title_operation_id])
        for _ in range(2):
            self.assertRedirects(self.client.post(undo, dict(company=2, date=self.sale.date, reason='Erro')), self.bill_url)
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.remaining, D('0.40'))
        self.assertEqual(self.client.get(self.partner_url).context['balance'], self.bill.remaining)
        self.assertEqual(AgroPayment.objects.count(), 3)
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(FinancialEntry.objects.count(), 4)
        self.assertEqual(sum(FinancialEntry.objects.values_list('amount', flat=True)), 97)
        self.assertEqual(FinancialTitle.objects.count(), 2)

    def test_agro_linked_title_guards(self):
        from datetime import timedelta
        from django.db import transaction, IntegrityError
        from apps.commissions.models import AgroTitleLink, AgroPayment
        from apps.finance.models import FinancialEntry
        self.commission_payable()
        self.assertEqual(self.client.post(self.link_url, dict(self.binding, sales_company=1)).status_code, 409)
        self.client.post(self.link_url, dict(self.binding, confirmed=''))
        self.client.post(self.link_url, dict(self.binding, title=f'{self.bill.pk}:9'))
        self.assertFalse(AgroTitleLink.objects.exists())
        with transaction.atomic(), self.assertRaises(IntegrityError):
            AgroTitleLink.objects.create(title=FinancialTitle.objects.get(source='sale'),
                partner=self.plan.rule.partner, actor=self.actor, reason='Origem incorreta')
        self.bind_commission()
        for change in (dict(date=self.sale.date + timedelta(days=1)), dict(interest=1, actual=2, notes='Juros')):
            self.assertEqual(self.client.post(self.bill_url, self.commission_settlement(1, **change)).status_code, 200)
        self.assertFalse(AgroPayment.objects.exists())
        self.assertEqual(FinancialEntry.objects.count(), 1)
        self.client.post(reverse('agro_title_cancel', args=[self.bill.pk]),
            dict(company=2, revision=self.bill.revision, reason='Incorreto'))
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.status, 'OPEN')
        for company in ('1', 'group'):
            self.select(company)
            self.assertEqual(self.client.get(self.link_url).status_code, 403)
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(self.link_url).status_code, 403)

    def test_agro_linked_title_receipt_reversal(self):
        from decimal import Decimal as D
        from apps.finance.models import FinancialEntry
        self.commission_payable(50)
        self.bind_commission()
        self.assertEqual(self.bill.amount, D('3.50'))
        sale_title = FinancialTitle.objects.get(source='sale')
        receipt = sale_title.operations.get()
        self.client.post(reverse('agro_receive_reverse', args=[self.sale.pk, receipt.pk]),
                         dict(sales_company='2', date=self.sale.date, reason='Estorno'))
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.status, 'CANCELLED')
        self.assertEqual(sum(FinancialEntry.objects.values_list('amount', flat=True)), 0)

    def test_agro_linked_title_partial_return_undo(self):
        from decimal import Decimal as D
        from apps.finance.models import FinancialEntry
        self.commission_payable(50)
        self.bind_commission()
        self.receive_agro(50)
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.amount, 7)
        row = self.finish_return()
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.amount, D('3.35'))
        self.undo_return(row)
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.amount, 7)
        self.assertEqual(FinancialEntry.objects.count(), 2)

    def test_agro_linked_title_carry_and_offset(self):
        from datetime import timedelta
        from decimal import Decimal as D
        from unittest.mock import patch
        from django.utils import timezone
        from apps.commissions.agro_closing import calculate
        from apps.commissions.models import AgroPayment
        from apps.finance.models import FinancialEntry
        self.commission_payable(50)
        self.bind_commission()
        self.assertRedirects(self.client.post(self.bill_url, self.commission_settlement('3.50')), self.bill_url)
        data = self.plan_request(rate=5)
        self.assertRedirects(self.client.post(self.adjust_url, data), self.partner_url)
        month = self.sale.date.replace(day=1)
        following = (month + timedelta(days=32)).replace(day=1)
        partner = self.plan.rule.partner
        self.assertEqual(calculate(partner, month)['balance'], '-1.75')
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(days=(following-self.sale.date).days)):
            self.client.force_login(self.actor)
            self.select('2')
            days = (timezone.localdate()-self.sale.date).days
            current = timezone.localdate().replace(day=1)
            self.receive_agro(20, days)
            summary = calculate(partner, current)
            self.assertEqual(summary['opening'], '-1.75')
            self.assertEqual(D(summary['balance']), D('-1.05'))
            self.receive_agro(30, days)
            self.assertEqual(D(calculate(partner, current)['balance']), 0)
            self.assertEqual(AgroPayment.objects.count(), 1)
            self.assertEqual(FinancialEntry.objects.count(), 4)
            self.assertEqual(FinancialTitle.objects.count(), 2)

    def test_agro_linked_title_future_refresh(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone
        self.commission_payable(50)
        self.bind_commission()
        self.receive_agro(50, 1)
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.amount, 3.5)
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(days=1)):
            for _ in range(2):
                self.assertRedirects(self.client.post(self.link_url, dict(sales_company=2, action='refresh')),
                                     self.partner_url)
            self.bill.refresh_from_db()
            self.assertEqual(self.bill.amount, 7)
            self.assertEqual(self.bill.edits.count(), 2)

    def test_agro_linked_audit_and_company(self):
        from apps.commissions.models import AgroTitleLink
        from apps.commissions.agro_closing import calculate
        from apps.commissions.agro_statements import project
        from apps.finance.services import create_title
        from decimal import Decimal
        from django.db import transaction, IntegrityError
        self.commission_payable()
        other = create_title(actor=self.actor, key=uuid4(), data=dict(
            category='ACCRUED_COMMISSION', direction='PAY', description='Título exclusivo da matriz',
            date=self.sale.date, due_date=self.sale.date, amount=Decimal('25')))
        self.assertNotContains(self.client.get(self.link_url), other.description)
        self.client.post(self.link_url, dict(self.binding, title=f'{other.pk}:0'))
        self.assertFalse(AgroTitleLink.objects.exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            AgroTitleLink.objects.create(title=other, partner=self.plan.rule.partner, actor=self.actor, reason='Inválido')
        self.bind_commission()
        edit = dict(company=2, direction='PAY', description=self.bill.description, date=self.sale.date,
                    due_date=self.sale.date, amount=8, category='OTHER', account=self.bank.pk,
                    reason='Reclassificação indevida', revision=self.bill.revision)
        self.assertContains(self.client.post(reverse('agro_title_edit', args=[self.bill.pk]), edit),
                            'pertencem à apuração')
        self.assertRedirects(self.client.post(self.bill_url, self.commission_settlement(1)), self.bill_url)
        operation = self.bill.operations.get()
        self.client.post(reverse('agro_payment_reverse', args=[self.bill.pk, operation.pk]),
                         dict(company=2, date=self.sale.date, reason='Erro'))
        partner = self.plan.rule.partner
        month = self.sale.date.replace(day=1)
        summary = calculate(partner, month)
        self.assertEqual(summary['paid'], '0.00')
        for mode in ('payment', 'full', 'audit'):
            sections = project(partner, month, summary, None, mode, {})[2]
            refs = [s.rows for s in sections if s.title == 'Vínculos financeiros da Agro']
            if mode == 'audit':
                self.assertEqual([r[1:] for r in refs[0]], [
                    [self.bill.pk, operation.pk, self.sale.date, 1],
                    [self.bill.pk, operation.reversal.pk, self.sale.date, -1]])
            else:
                self.assertFalse(refs)
        other.refresh_from_db()
        self.assertEqual((other.amount, other.settled), (25, 0))

    def agro_report(self, mode='payment', *, month=None, costs=True, **options):
        from apps.commissions.agro_closing import calculate
        from apps.commissions.agro_statements import project
        partner = self.plan.rule.partner
        month = month or self.sale.date.replace(day=1)
        summary = calculate(partner, month)
        return project(partner, month, summary, None, mode, options, show_tax=costs, show_customers=True)

    def test_agro_statement_commercial_parts(self):
        from decimal import Decimal as D
        from apps.commissions.statement_pdf import render
        from apps.reporting.test_pdf_layout import render_with_text
        self.data['customer_name'] = 'Comprador de teste'
        self.commission_terms()
        self.receive_agro(50)
        report = self.agro_report(parts='on')
        sections = {s.title:s for s in report[2]}
        self.assertEqual([r[1] for r in sections['Indicadores comerciais'].rows], [100,50,50,7])
        table = sections['Recebimentos do período']
        self.assertEqual([r[4] for r in table.rows[:-1]], ['1/2','2/2'])
        self.assertEqual(table.rows[0][1], 'Comprador de teste')
        self.assertEqual(table.rows[0][5:9], [100,23,7,70])
        self.assertEqual(table.rows[1][5:9], [None]*4)
        self.assertEqual(table.rows[-1][-2:], [50,D('4.81')])
        self.assertEqual(sum(r[1] for r in sections['Conferência do líquido'].rows), D('4.81'))
        self.assertNotIn('Variação por venda', sections)
        self.assertNotIn('Previsão mensal', sections)
        _, drawn = render_with_text(render, [report], 'Emissor de teste')
        self.assertIn((1,'VENDAS DO PERÍODO'), drawn)
        self.assertIn((1,'R$ 4,81'), drawn)
        compact = {s.title:s for s in self.agro_report('full', costs=False, parts='false', products='false')[2]}
        lines = compact['Recebimentos do período']
        self.assertEqual(len(lines.rows), 2)
        self.assertNotIn('Custos NF', lines.headers)
        self.assertNotIn('Impostos NF', lines.headers)
        self.assertNotIn('Produtos vendidos', compact)
        self.assertEqual(lines.rows[-1][-2:], [50,D('4.81')])
        self.assertEqual(compact['Vendas em aberto'].rows[0][-2:], [50, D('2.19')])
        audit = {s.title:s for s in self.agro_report('audit', parts='on')[2]}
        self.assertIn('Variação por venda', audit)
        self.assertIn('Produtos vendidos', audit)
        self.assertEqual(audit['Parcelas em aberto'].rows[0][3], '2/2')

    def test_agro_statement_credit_next_month(self):
        from datetime import timedelta
        from decimal import Decimal as D
        from unittest.mock import patch
        from django.utils import timezone
        self.commission_payable(50)
        self.bind_commission()
        self.client.post(self.bill_url, self.commission_settlement('3.50'))
        data = self.plan_request(rate=5)
        self.client.post(self.adjust_url, data)
        month = (self.sale.date.replace(day=1)+timedelta(days=32)).replace(day=1)
        days = (month-self.sale.date).days
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(days=days)):
            self.client.force_login(self.actor)
            self.select('2')
            self.receive_agro(20, days)
            for mode in ('payment','full','audit'):
                report = self.agro_report(mode, month=month, parts='on')
                finance = dict(report[2][0].rows)
                self.assertEqual(finance['Saldo devedor anterior'], D('1.75'))
                self.assertEqual(finance['Compensações realizadas'], D('0.70'))
                self.assertEqual(finance['Saldo devedor a transportar'], D('1.05'))
                self.assertEqual([r[1] for r in report[2][2].rows],[0,20,30,0])
                self.assertEqual(sum(r[1] for r in report[2][3].rows), D('-1.05'))

    def test_agro_statement_historical_cost_tax_and_reversal(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone
        self.commission_sale()
        self.receive_agro(100)
        original = self.agro_report(parts='on')
        month = (self.sale.date.replace(day=1)+timedelta(days=32)).replace(day=1)
        days = (month-self.sale.date).days
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(days=days)):
            self.client.force_login(self.actor)
            self.select('2')
            self.client.post(reverse('agro_tax_change', args=[self.data['tax_rule']]),
                dict(sales_company=2, effective_from=self.sale.date, rate=9, base='REVENUE', reason='Revisão', revision=0))
            self.sale.refresh_from_db()
            self.assertEqual(self.sale.tax_amount, 9)
            url = reverse('sale_correct_cost', args=[self.sale.pk])
            data = {'key': uuid4(), 'revision': self.sale.revision, 'reason': 'Ajustar CMV', 'sales_company': '2',
                    f'cost_{self.sale.items.get().pk}': '12'}
            preview = self.client.post(url, data)
            self.assertEqual(self.client.post(url, dict(data, confirm=1,
                preview_token=preview.context['preview_token'])).status_code, 302)
            op = FinancialTitle.objects.get(sale=self.sale).operations.get()
            self.client.post(reverse('agro_receive_reverse', args=[self.sale.pk, op.pk]),
                             dict(sales_company=2, date=month, reason='Estorno'))
            self.assertEqual(self.agro_report(parts='on')[2], original[2])
            report = self.agro_report('full', month=month, parts='on')
            sections = {s.title:s for s in report[2]}
            self.assertEqual(sections['Recebimentos do período'].rows[-1][-2], -100)
            self.assertEqual(sections['Parcelas em aberto'].rows[0][-2], 100)
            self.assertEqual(sum(r[1] for r in sections['Conferência do líquido'].rows), 0)

    def test_agro_dre_company_sources_months_and_channel(self):
        from datetime import timedelta
        from decimal import Decimal
        self.create()
        self.client.post(self.detail, self.post)
        self.sale.refresh_from_db()
        start = self.sale.date.replace(day=1) - timedelta(days=1)
        period = dict(start=start, end=self.sale.date)
        url = reverse('agro_dre')
        page = self.client.get(url, period)
        self.assertContains(page, 'CMV efetivo')
        self.assertNotContains(page, self.channel.name)
        self.assertEqual(len(page.context['months']), 2)
        self.assertEqual(page.context['report']['result'], 70)
        api = reverse('dre_api')
        result = self.client.get(api, period)
        self.assertEqual(Decimal(result.json()['result']), 70)
        self.assertIn('no-store', result['Cache-Control'])
        for line in page.context['lines']:
            self.assertEqual(sum(c['value'] for c in line['months']), line['value'])
            detail = self.client.get(line['url'])
            self.assertEqual(detail.context['total'], line['value'], line['label'])
            if line['value']:
                self.assertEqual(detail.context['page'][0]['url'], reverse('sale_detail', args=[self.sale.pk]))
        link = page.context['lines'][-1]['url']
        self.assertEqual(self.client.get(link + '&start=' + str(self.sale.date)).status_code, 404)
        self.assertEqual(self.client.get(link + '&channel=' + str(self.sale.channel_id)).status_code, 404)
        self.assertEqual(self.client.post(link).status_code, 405)
        channel = dict(period, channel=self.sale.channel_id)
        filtered = self.client.get(url, channel)
        self.assertIsNone(filtered.context['report']['result'])
        self.assertIsNone(self.client.get(api, channel).json()['ebitda'])
        origin = self.client.get(filtered.context['lines'][0]['url'])
        self.assertIn('channel='+str(self.sale.channel_id), origin.context['back'])
        for target in [url, api, reverse('report_export', args=['dre', 'xlsx'])]:
            self.assertEqual(self.client.get(target, dict(period, channel=self.channel.pk)).status_code, 400)
        self.select('1')
        self.assertEqual(self.client.get(link).status_code, 404)
        self.assertEqual(Decimal(self.client.get(api, period).json()['result']), 0)
        self.select('group')
        for target in [api, link, reverse('report_export', args=['dre', 'pdf'])]:
            self.assertEqual(self.client.get(target, period).status_code, 403)
        self.select('2')
        self.client.post(self.detail, dict(self.post, revision=2, action='cancel', reason='Devolução'))
        self.assertEqual(self.client.get(link).context['total'], 0)

    def test_agro_dre_exports_and_privileges(self):
        from io import BytesIO
        from unittest.mock import patch
        from zipfile import ZipFile
        from xml.etree import ElementTree as ET
        from apps.reporting.files import pdf, NS
        Company.objects.filter(pk=2).update(name='Agro Exemplo')
        self.commission_sale()
        params = dict(start=self.sale.date, end=self.sale.date)
        page = self.client.get(reverse('agro_dre'), params)
        total = page.context['report']['result']
        self.assertEqual(total, self.sale.contribution)
        xlsx = reverse('report_export', args=['dre', 'xlsx'])
        output = reverse('report_export', args=['dre', 'pdf'])
        self.assertContains(page, 'report_owner=2')
        with patch('apps.reporting.exports.pdf', wraps=pdf) as rendered:
            doc = self.client.get(output, params)
            self.assertTrue(doc.content.startswith(b'%PDF'))
            dataset, label = rendered.call_args.args
            self.assertEqual(dict(dataset.rows)['Resultado gerencial'], total)
            self.assertEqual(label, 'Agro Exemplo · 12345678000299')
            self.assertEqual(rendered.call_args.kwargs['brand'], '#14532D')
        with ZipFile(BytesIO(self.client.get(xlsx, params).content)) as book:
            self.assertIn(b'FF14532D', book.read('xl/styles.xml'))
            sheet = book.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'12345678000299', sheet)
            rows = ET.fromstring(sheet).findall(f'.//{{{NS}}}row')
            row = next(row for row in rows if 'Resultado gerencial' in ''.join(row.itertext()))
            self.assertEqual(total, type(total)(row[1].findtext(f'{{{NS}}}v')))
        self.select('1')
        self.assertEqual(self.client.get(output, dict(params, report_owner=2)).status_code, 409)
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2, rules={'core.view_dre': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.get(reverse('dre_api'), params).status_code, 200)
        self.assertNotContains(self.client.get(reverse('agro_dre'), params), '/dre/lancamentos/')
        self.assertEqual(self.client.get(page.context['lines'][0]['url']).status_code, 403)
        self.assertEqual(self.client.get(output, params).status_code, 403)
        grant.rules = {'core.export_dre':True}
        grant.save()
        self.assertEqual(self.client.get(reverse('dre_api'), params).status_code, 403)
        self.assertEqual(self.client.get(xlsx, params).status_code, 403)

    def test_agro_sales_sheet_channels_cost_access_and_files(self):
        from io import BytesIO
        from zipfile import ZipFile
        from unittest.mock import patch
        from apps.reporting.files import pdf
        self.commission_sale()
        url = reverse('sales_sheet')
        params = {'start':self.sale.date, 'end':self.sale.date, 'channel':self.sale.channel_id}
        page = self.client.get(url, params)
        self.assertContains(page, self.sale.channel.name)
        self.assertNotContains(page, self.channel.name)
        self.assertEqual(page.context['company_totals']['revenue'], self.sale.revenue)
        self.assertEqual(page.context['groups'][0]['totals']['contribution'], self.sale.contribution)
        self.assertEqual(self.client.get(url, dict(params, channel=self.channel.pk)).status_code, 400)
        xlsx = reverse('report_export', args=['sales','xlsx'])
        with ZipFile(BytesIO(self.client.get(xlsx, params).content)) as book:
            sheets = b''.join(book.read(k) for k in book.namelist() if k.startswith('xl/worksheets'))
            self.assertIn(b'12345678000299', sheets)
            self.assertIn(b'Loja Agro', sheets)
            self.assertIn('CMV histórico'.encode(), sheets)
            self.assertNotIn(self.channel.name.encode(), sheets)
        with patch('apps.reporting.exports.pdf', wraps=pdf) as rendered:
            response = self.client.get(reverse('report_export',args=['sales','pdf']), params)
            self.assertTrue(response.content.startswith(b'%PDF'))
            self.assertEqual(rendered.call_args.kwargs['brand'], '#14532D')
            self.assertEqual(rendered.call_args.args[0].totals['revenue'], self.sale.revenue)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_sales_report':True, 'core.export_sales':True})
        self.client.force_login(self.operator)
        self.select('2')
        page = self.client.get(url, params)
        self.assertEqual(page.status_code, 200)
        self.assertFalse({'cmv','margin','commission','contribution'} & {c['key'] for c in page.context['columns']})
        with ZipFile(BytesIO(self.client.get(xlsx, params).content)) as book:
            text = b''.join(book.read(k) for k in book.namelist()).decode()
            for blocked in ('CMV', 'COMISSÃO', 'Contribuição', 'Margem', 'Canal teste'):
                self.assertNotIn(blocked, text)

    def test_agro_review_realized_and_cancellation(self):
        from datetime import timedelta
        from decimal import Decimal
        from apps.finance.models import FinancialOperation
        from apps.commissions.models import AgroPayment
        self.commission_sale()
        self.receive_agro(50)
        self.receive_agro(50, days=2)
        url = reverse('agro_commission_review')
        detail = reverse('agro_commission_detail', args=[self.plan.pk])
        day = self.sale.date
        counts = [FinancialOperation, FinancialTitle, StockMovement, AgroPayment]
        before = [m.objects.count() for m in counts]
        response = self.client.get(url, dict(payee=self.plan.rule.partner_id, period='today', receipt='PARTIAL',
                                              state='PARTIAL', received_start=day, received_end=day, order='credit'))
        self.assertContains(response, self.sale.reference)
        self.assertContains(response, detail)
        self.assertContains(response, 'Parcialmente liberada')
        self.assertEqual(response.context['due'], Decimal('3.50'))
        self.assertEqual(response.context['page'][0]['credit'], self.client.get(self.partner_url).context['balance'])
        self.assertEqual(self.client.get(detail).context['row']['principal'], 50)
        for query in (dict(received_start=day + timedelta(days=1)), dict(period='yesterday'),
                      dict(receipt='FULL'), dict(state='RELEASED'), dict(payment='PAID')):
            self.assertNotContains(self.client.get(url, query), self.sale.reference)
        for query in (dict(payee=999999), dict(state='PAID'), dict(received_start=day, received_end=day-timedelta(days=1))):
            self.assertEqual(self.client.get(url, query).status_code, 400)
        for path in (url, detail):
            self.assertEqual(self.client.post(path, self.post).status_code, 405)
        self.assertEqual(before, [m.objects.count() for m in counts])
        for op in FinancialTitle.objects.get().operations.all():
            self.client.post(reverse('agro_receive_reverse', args=[self.sale.pk, op.pk]),
                             dict(sales_company='2', date=day, reason='Estorno'))
        self.assertNotContains(self.client.get(url, {'received_start': day}), self.sale.reference)
        self.assertContains(self.client.get(url, dict(receipt='OPEN', state='FORECAST')), self.sale.reference)
        self.client.post(self.detail, dict(self.post, revision=2, action='cancel', reason='Teste'))
        self.assertContains(self.client.get(url, dict(state='CANCELLED')), self.sale.reference)
        self.assertNotContains(self.client.get(detail), 'Vencimentos vigentes')
        self.assertEqual(self.client.get(detail).context['row']['pending'], 0)

    def test_agro_review_employee_revised_terms(self):
        from datetime import timedelta
        from apps.commissions.models import AgroPartner
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_own_commissions': True})
        self.data.update(customer_name='Cliente confidencial')
        data = self.commission_terms()
        self.assertRedirects(self.client.post(self.schedule_url, data), self.partner_url)
        person = self.plan.rule.partner
        other = AgroPartner.objects.create(name='Outro parceiro')
        edit = reverse('agro_commission_edit', args=[person.pk])
        self.assertRedirects(self.client.post(edit, dict(sales_company=2, user=self.operator.pk,
            kind='PARTNER_PROFIT', active='on', revision=0, reason='Cadastro')), reverse('agro_commissions'))
        url = reverse('agro_commission_review')
        detail = reverse('agro_commission_detail', args=[self.plan.pk])
        self.assertContains(self.client.get(url, dict(q='confidencial')), self.sale.reference)
        self.assertNotContains(self.client.get(url, dict(payee=other.pk)), self.sale.reference)
        self.client.force_login(self.operator)
        self.select('2')
        original = (self.sale.date + timedelta(days=5)).strftime('%d/%m/%Y')
        revised = (self.sale.date + timedelta(days=30)).strftime('%d/%m/%Y')
        for link in (reverse('agro_commission_mine'), detail):
            page = self.client.get(link)
            self.assertContains(page, revised)
            self.assertNotContains(page, original)
            self.assertNotContains(page, 'R$ 60,00')
            self.assertNotContains(page, 'Cliente confidencial')
            self.assertNotContains(page, 'Reprogramar parcelas')
            self.assertNotContains(page, 'Cronograma de comissão atualizado.')
        page = self.client.get(url, dict(payee=other.pk, mine='0', q=self.sale.pk))
        self.assertContains(page, self.sale.reference)
        self.assertNotContains(page, other.name)
        self.assertNotContains(page, 'Cliente confidencial')
        self.assertNotContains(self.client.get(url, dict(q='confidencial')), self.sale.reference)
        self.assertIn('no-store', page['Cache-Control'])
        grant.rules = {}
        grant.save()
        for path in (url, detail):
            self.assertEqual(self.client.get(path).status_code, 403)

    def test_agro_review_rejects_foreign_plan(self):
        from apps.commissions.models import Payee
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_own_commissions': True})
        self.register_agro(user=self.operator.pk)
        self.data.update(customer_name='Cliente sem acesso')
        self.commission_sale()
        Payee.objects.create(name=self.plan.rule.partner.name, user=self.operator)
        url = reverse('agro_commission_review')
        detail = reverse('agro_commission_detail', args=[self.plan.pk])
        for company in ('1', 'group'):
            self.select(company)
            for path in (url, detail):
                self.assertEqual(self.client.get(path).status_code, 403)
        self.client.force_login(self.operator)
        self.select('2')
        self.assertNotContains(self.client.get(url, dict(payee=self.plan.rule.partner_id)), self.sale.reference)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(reverse('agro_commission_detail', args=[2**64])).status_code, 404)
        grant.rules = {'core.manage_commissions': True}
        grant.save()
        self.assertContains(self.client.get(url), self.sale.reference)
        self.assertNotContains(self.client.get(url), 'Cliente sem acesso')
        self.assertNotContains(self.client.get(url, dict(q='Cliente sem acesso')), self.sale.reference)
        self.assertContains(self.client.get(detail), self.sale.reference)
        self.assertEqual(self.client.get(detail, dict(mine=1)).status_code, 403)
        grant.rules = {'core.view_own_commissions': True}
        grant.save()
        profile = self.operator.agro_commission_profile
        profile.active = False
        profile.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_agro_review_debt_and_return(self):
        from decimal import Decimal
        self.commission_terms()
        self.receive_agro(100)
        self.client.post(self.partner_url, dict(action='pay', key=uuid4(), reason='Pago', amount=7, sales_company='2'))
        url = reverse('agro_commission_review')
        detail = reverse('agro_commission_detail', args=[self.plan.pk])
        self.assertContains(self.client.get(url, dict(payment='PAID')), self.sale.reference)
        returned = self.finish_return()
        page = self.client.get(url, dict(payment='NEGATIVE', order='pending'))
        self.assertContains(page, self.sale.reference)
        self.assertEqual(page.context['debt'], -self.client.get(self.partner_url).context['balance'])
        self.assertEqual(page.context['due'], 0)
        self.assertEqual([v for _, v in self.client.get(detail).context['terms']], [Decimal('20'), Decimal('30')])
        self.undo_return(returned)
        self.assertEqual([v for _, v in self.client.get(detail).context['terms']], [Decimal('20'), Decimal('80')])
        self.assertNotContains(self.client.get(url, dict(payment='NEGATIVE')), self.sale.reference)

    def test_agro_review_payment_history(self):
        from apps.commissions.models import AgroPayment, AgroPartner
        from apps.finance.models import FinancialOperation
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_own_commissions': True})
        self.commission_sale()
        self.receive_agro(100)
        other = AgroPartner.objects.create(name='Outro parceiro')
        url = reverse('agro_commission_payments')
        self.client.post(self.partner_url, dict(action='pay', key=uuid4(), reason='Anotação reservada', amount=7,
                                              sales_company='2'))
        paid = AgroPayment.objects.get()
        self.client.post(self.partner_url, dict(action='undo', reverse_id=paid.pk, key=uuid4(), reason='Correção',
                                              sales_company='2'))
        self.assertEqual(AgroPayment.objects.count(), 2)
        page = self.client.get(url, dict(payee=paid.partner_id, start=self.sale.date, end=self.sale.date))
        self.assertContains(page, 'Anotação reservada')
        self.assertContains(page, f'{self.partner_url}#pagamento-{paid.pk}')
        self.assertContains(page, f'Estorno do pagamento #{paid.pk}')
        self.assertContains(page, 'Pagamento estornado no registro')
        self.assertNotContains(self.client.get(url, dict(kind='payment')), 'Estorno do pagamento')
        self.assertNotContains(self.client.get(url, dict(kind='reversal')), 'Anotação reservada')
        self.assertContains(self.client.get(url, dict(payee=other.pk)), 'Nenhum registro encontrado.')
        self.assertEqual(self.client.post(url, self.post).status_code, 405)
        self.assertEqual(self.client.get(url, dict(start='inválido')).status_code, 400)
        for company in ('group', '1'):
            self.select(company)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.select('2')
        edit = reverse('agro_commission_edit', args=[paid.partner_id])
        self.assertRedirects(self.client.post(edit, dict(sales_company=2, user=self.operator.pk,
            kind='PARTNER_PROFIT', active='on', revision=0, reason='Vínculo')), reverse('agro_commissions'))
        self.client.force_login(self.operator)
        self.select('2')
        page = self.client.get(url, dict(payee=other.pk))
        self.assertContains(page, f'Estorno do pagamento #{paid.pk}')
        for hidden in ('Anotação reservada', 'Sem lançamento bancário', self.partner_url, other.name):
            self.assertNotContains(page, hidden)
        grant.active = False
        grant.save()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(FinancialOperation.objects.count(), 1)
        self.assertEqual(AgroPayment.objects.count(), 2)

    def unassigned_agro_sale(self, *, cost=None):
        self.person = self.register_agro()
        self.data.update(customer_name='Comprador de teste')
        if cost is not None:
            self.data.update(agro_fixed=cost, agro_fix='on')
        self.create()
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        self.sale.refresh_from_db()
        self.new_plan = reverse('agro_commission_new')
        self.assign_url = reverse('agro_commission_sale', args=[self.sale.pk])
        self.receivable = reverse('agro_receivable', args=[self.sale.pk])

    def assignment_data(self, **changes):
        page = self.client.get(self.assign_url)
        self.assertContains(page, 'Vincular plano à venda')
        form = page.context['form']
        data = dict(sales_company='2', sale=self.sale.pk, key=form['key'].value(), target=form['target'].value(),
                    payee=self.person.pk, reason='Vínculo complementar', first_date=self.sale.date,
                    count=1, days=30, customer='Comprador de teste')
        return dict(data, **changes)

    def test_agro_assignment_existing_receipt_and_replay(self):
        from decimal import Decimal
        from datetime import timedelta
        from django.db import connection, transaction, DatabaseError
        from apps.commissions.models import AgroPlan, AgroRule, AgroPayment
        from apps.commissions.agro import statement
        from apps.finance.models import FinancialOperation
        from .models import SaleCorrection
        self.unassigned_agro_sale()
        self.client.post(self.receivable, dict(sales_company=2, action='register',
                         revision=self.sale.revision, due_date=self.sale.date))
        self.receive_agro(10)
        opening = list(StockMovement.objects.values()), list(FinancialTitle.objects.values()), list(FinancialOperation.objects.values())
        self.assertContains(self.client.get(self.new_plan, {'q':'Comprador'}), self.assign_url)
        pages = (self.detail, reverse('sale_detail',args=[self.sale.pk]))
        for url in pages:
            self.assertContains(self.client.get(url), self.assign_url)
        due = self.sale.date + timedelta(days=20)
        data = self.assignment_data(schedule=f'{self.sale.date:%d/%m/%Y};20,00\n{due:%d/%m/%Y};80,00')
        first = self.client.post(self.assign_url, data)
        plan = AgroPlan.objects.get()
        for response in (first, self.client.post(self.assign_url, data)):
            self.assertRedirects(response, reverse('agro_commission_detail', args=[plan.pk]))
        connection.check_constraints()
        self.sale.refresh_from_db()
        self.assertEqual((self.sale.commission, plan.original), (7, 7))
        self.assertEqual((plan.rule.source, plan.contract.terms[1]['due_date']), ('PAYEE', str(due)))
        self.assertEqual(statement(self.person)['balance'], Decimal('1.75'))
        self.assertEqual(self.sale.commission_installments, [])
        self.assertEqual(SaleCorrection.objects.get().after['commission_trigger'], 'PLAN')
        self.assertFalse(AgroPayment.objects.exists())
        self.assertEqual(AgroRule.objects.count(), 1)
        self.assertEqual(opening, (list(StockMovement.objects.values()), list(FinancialTitle.objects.values()),
                                   list(FinancialOperation.objects.values())))
        self.assertNotContains(self.client.get(self.new_plan), self.assign_url)
        for url in pages:
            page = self.client.get(url)
            self.assertContains(page, reverse('agro_commission_detail', args=[plan.pk]))
            self.assertNotContains(page, self.assign_url)
        self.assertEqual(self.client.get(self.assign_url).status_code, 404)
        self.assertContains(self.client.post(self.assign_url, dict(data, rate=9)), 'Envio já utilizado')
        with self.assertRaises(DatabaseError), transaction.atomic():
            AgroPlan.objects.update(assigned_customer='Outra pessoa')
        self.receive_agro(90)
        self.assertEqual(statement(self.person)['balance'], 7)

    def test_agro_assignment_zero_and_preexisting_cost(self):
        from apps.commissions.models import AgroPlan
        from apps.commissions.agro import statement
        self.unassigned_agro_sale(cost='12')
        self.assertEqual(self.client.get(self.assign_url).context['form']['override_total'].value(), 12)
        data = self.assignment_data(override_total='0', rate=9)
        self.assertEqual(self.client.post(self.assign_url, data).status_code, 302)
        plan = AgroPlan.objects.get()
        self.sale.refresh_from_db()
        self.assertEqual((plan.rule.source, plan.contract.fixed_total, self.sale.commission), ('FIXED', 0, 0))
        self.assertEqual(statement(self.person)['balance'], 0)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(list(self.sale.corrections.order_by('pk').values_list('after__commission_trigger', flat=True)),
                         ['MANUAL_COST', 'PLAN'])

    def test_agro_assignment_scopes_and_stale_data(self):
        from apps.commissions.models import AgroPlan, AgroRule
        self.unassigned_agro_sale()
        data = self.assignment_data()
        for query in (dict(target='inválido'), dict(sales_company=['1', '2']), dict(sale=self.sale.pk+1),
                      dict(key=uuid4()), dict(sales_company='1'), dict(payee=[self.person.pk, self.person.pk]),
                      dict(override_total=['0', '10'])):
            self.assertEqual(self.client.post(self.assign_url, dict(data, **query)).status_code, 409)
        path = reverse('agro_commission_sale', args=[self.sale.pk+1])
        self.assertEqual(self.client.post(path, data).status_code, 409)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertContains(self.client.post(self.assign_url, dict(data, schedule=f'{self.sale.date:%d/%m/%Y};30')),
                            'devem somar')
        self.assertContains(self.client.post(self.assign_url, dict(data, payee=99999)), 'errorlist')
        for company in ('group','1'):
            self.select(company)
            self.assertEqual(self.client.get(self.new_plan).status_code, 403)
            self.assertEqual(self.client.post(self.assign_url, data).status_code, 403)
        self.select('2')
        self.register_agro(name='Adicional')
        self.assertContains(self.client.post(self.assign_url, data), 'Cadastro ou percentual alterado')
        fresh = self.assignment_data()
        self.client.post(self.detail, dict(self.post, revision=self.sale.revision, action='cancel', reason='Cancelar'))
        self.assertContains(self.client.post(self.assign_url, fresh), 'Venda alterada')
        self.assertFalse(AgroPlan.objects.exists())
        self.assertFalse(AgroRule.objects.exists())

    def test_agro_assignment_grants_and_private_customer(self):
        self.unassigned_agro_sale()
        forged = self.assignment_data()
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_own_commissions': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertEqual(self.client.post(self.assign_url, forged).status_code, 403)
        self.assertEqual(self.client.get(self.new_plan).status_code, 403)
        grant.rules = {'core.manage_commissions': True}
        grant.save()
        self.assertEqual(self.client.post(self.assign_url, forged).status_code, 409)
        self.assertNotContains(self.client.get(self.new_plan), 'Comprador de teste')
        self.assertNotContains(self.client.get(self.assign_url), 'Comprador de teste')
        self.assertNotContains(self.client.get(self.new_plan, {'q':'Comprador'}), self.assign_url)
        data = self.assignment_data()
        grant.active = False
        grant.save()
        self.assertEqual(self.client.post(self.assign_url, data).status_code, 403)

    def test_agro_assignment_reversal_and_account_permissions(self):
        from apps.commissions.models import AgroPayment
        from apps.finance.models import FinancialAccount, FinancialEntry
        self.unassigned_agro_sale()
        self.client.post(self.receivable, dict(sales_company=2, action='register',
                         revision=self.sale.revision, due_date=self.sale.date))
        self.receive_agro(50)
        self.assertEqual(self.client.post(self.assign_url, self.assignment_data()).status_code, 302)
        route = reverse('agro_commission_partner', args=[self.person.pk])
        bank = FinancialAccount.objects.get(company_id=2)
        payment = dict(sales_company=2, action='pay', reason='Pagamento confirmado',
                       bank_account=bank.pk, amount='3.50', key=uuid4())
        for malformed in [dict(amount=['1','2']),dict(bank_account=[bank.pk,'']),dict(action=['undo','pay'])]:
            self.assertEqual(self.client.post(route, dict(payment, **malformed)).status_code, 409)
        self.assertFalse(AgroPayment.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(route, payment), route)
        paid = AgroPayment.objects.get()
        self.assertEqual(FinancialEntry.objects.count(), 2)
        undo = dict(sales_company=2, action='undo', key=uuid4(), reverse_id=paid.pk, reason='Reverter')
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.manage_commissions':True, 'core.view_finance':True, 'core.operate_finance':True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertNotContains(self.client.get(route), 'Estornar registro e movimento financeiro')
        self.assertEqual(self.client.post(route, undo).status_code, 403)
        self.assertEqual(AgroPayment.objects.count(), 1)
        self.assertEqual(FinancialEntry.objects.count(), 2)
        grant.rules['core.reverse_finance'] = True
        grant.save()
        self.assertContains(self.client.get(route), 'Estornar registro e movimento financeiro')
        for _ in range(2):
            self.assertRedirects(self.client.post(route, undo), route)
        self.assertEqual(FinancialEntry.objects.count(), 3)
        self.assertEqual(AgroPayment.objects.count(), 2)
        self.assertEqual(sum(FinancialEntry.objects.values_list('amount', flat=True)), 50)
        self.assertEqual(self.client.get(route).context['balance'], paid.amount)

    def test_agro_assignment_customer_export_scope(self):
        from io import BytesIO
        from zipfile import ZipFile
        self.unassigned_agro_sale()
        self.client.post(self.receivable, dict(sales_company=2, action='register',
                         revision=self.sale.revision, due_date=self.sale.date))
        self.receive_agro(50)
        data = self.assignment_data(customer='Cliente de repasse')
        self.assertEqual(self.client.post(self.assign_url, data).status_code, 302)
        route = reverse('agro_commission_closing', args=[self.person.pk])

        def sheets():
            response = self.client.get(route, {'report_type':'audit', 'export':'xlsx', 'products':'on'})
            self.assertEqual(response.status_code, 200)
            with ZipFile(BytesIO(response.content)) as book:
                return b''.join(book.read(path) for path in book.namelist())
        self.assertIn(b'Cliente de repasse', sheets())
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.customer_name, 'Comprador de teste')
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, rules={'core.manage_commissions':True})
        self.client.force_login(self.operator)
        self.select('2')
        private = sheets()
        self.assertNotIn(b'Cliente de repasse', private)
        self.assertNotIn(b'Comprador de teste', private)

    def test_agro_assignment_default_dre_and_rollback(self):
        from django.core.exceptions import ValidationError
        from unittest.mock import patch
        from apps.commissions.models import AgroPlan, AgroRule
        from apps.reporting.selectors import dre
        from .models import SaleCorrection
        self.unassigned_agro_sale()
        partner = self.register_agro(name='Vendedor individual', percent='', kind='EMPLOYEE')
        default = {'action': 'default', 'sales_company': 2, 'general-previous': 0,
                   'general-percent': 6, 'general-reason': 'Padrão por produto'}
        self.assertRedirects(self.client.post(self.settings_url, default), reverse('agro_commissions'))
        data = self.assignment_data(payee=partner.pk, count=3)
        period = dict(start=self.sale.date, end=self.sale.date)
        before = dre(period, company_id=2)['result']
        primary = dre(period, company_id=1)['result']
        with patch('apps.commissions.agro_assignment.reconcile_sale', side_effect=ValidationError('Falha simulada')):
            self.assertContains(self.client.post(self.assign_url, data), 'Falha simulada')
        self.assertFalse(AgroRule.objects.exists())
        self.assertFalse(SaleCorrection.objects.exists())
        self.assertEqual(dre(period, company_id=2)['result'], before)
        for _ in range(2):
            self.assertEqual(self.client.post(self.assign_url, data).status_code, 302)
        plan = AgroPlan.objects.get()
        self.assertEqual((plan.rule.source, plan.rule.basis, plan.original), ('DEFAULT', 'PRODUCTS', 6))
        self.assertEqual([part['amount'] for part in plan.contract.terms], ['33.33', '33.34', '33.33'])
        self.assertEqual(dre(period, company_id=2)['result'], before - 6)
        self.assertEqual(dre(period, company_id=1)['result'], primary)
        self.assertFalse(FinancialTitle.objects.exists())

    def test_agro_assignment_historical_cutoff(self):
        from datetime import datetime, time, timedelta
        from decimal import Decimal
        from unittest.mock import patch
        from django.utils import timezone
        from apps.commissions.agro_closing import calculate
        from apps.commissions.agro_statements import project
        from apps.commissions.models import AgroClosing, AgroPlan
        self.unassigned_agro_sale()
        self.client.post(self.receivable, dict(sales_company=2, action='register',
                         revision=self.sale.revision, due_date=self.sale.date))
        self.receive_agro(50)
        month = self.sale.date.replace(day=1)
        following = (month + timedelta(days=32)).replace(day=1)
        later = timezone.make_aware(datetime.combine(following, time(12)))
        with patch('django.utils.timezone.now', return_value=later):
            self.client.force_login(self.actor)
            self.select('2')
            route = reverse('agro_commission_closing', args=[self.person.pk])
            self.client.post(route, dict(month=month.strftime('%Y-%m'), sales_company='2'))
            snapshot = AgroClosing.objects.get()
            args = self.person, month, snapshot.snapshot, snapshot, 'audit', {}
            sections = [section.rows for section in project(*args, show_tax=True)[2]]
            response = self.client.post(self.assign_url, self.assignment_data(rate=5))
            self.assertEqual(response.status_code, 302)
            plan = AgroPlan.objects.get()
            self.assertEqual((plan.rule.source, plan.original), ('MANUAL', Decimal('3.50')))
            self.assertEqual(calculate(self.person, month), snapshot.snapshot)
            self.assertEqual([section.rows for section in project(*args, show_tax=True)[2]], sections)
            current = calculate(self.person, following)
            self.assertEqual(Decimal(current['opening']), 0)
            self.assertEqual(Decimal(current['balance']), Decimal('1.75'))
            self.assertEqual(len(current['lines']), 1)
            self.assertEqual(Decimal(current['lines'][0]['principal']), 0)
            self.assertEqual(Decimal(current['lines'][0]['difference']), Decimal('1.75'))
            self.assertEqual(AgroClosing.objects.get().snapshot, snapshot.snapshot)

    def test_portfolio_balances_and_exports(self):
        from decimal import Decimal
        from io import BytesIO
        from zipfile import ZipFile
        from apps.commissions.models import AgroClosing, AgroPartner, AgroPayment, Payee
        from apps.finance.models import FinancialEntry
        self.commission_sale()
        self.receive_agro(50)
        person = self.plan.rule.partner
        self.assertRedirects(self.client.post(self.partner_url, dict(sales_company=2, action='pay',
            reason='Pagamento único', amount='1.25', key=uuid4())), self.partner_url)
        Payee.objects.create(name='Apenas primária')
        for number in range(30):
            AgroPartner.objects.create(name=f'Parceiro Z{number:02d}')
        monthly = reverse('agro_commission_monthly')
        summary = self.client.get(reverse('agro_commission_closing', args=[person.pk])).context['summary']
        page = self.client.get(monthly)
        self.assertContains(page, self.sale.reference)
        self.assertNotContains(page, 'Apenas primária')
        self.assertEqual(len(page.context['page']), 25)
        self.assertEqual(page.context['totals']['due'], Decimal('2.25'))
        self.assertEqual(page.context['totals']['paid'], Decimal('1.25'))
        row = page.context['page'][0]
        self.assertEqual(row['lines'], summary['lines'])
        self.assertEqual(row['balance'], Decimal(summary['balance']))
        self.assertEqual(self.client.get(reverse('agro_commissions')).context['totals']['due'], row['balance'])
        self.assertEqual(self.client.get(monthly, dict(status='due')).context['page'].paginator.count, 1)
        self.assertEqual(self.client.get(monthly, dict(status='zero')).context['totals']['due'], 0)
        pdf = self.client.get(monthly, dict(export='pdf', payee=person.pk))
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.assertIn('no-store', pdf['Cache-Control'])
        with ZipFile(BytesIO(self.client.get(monthly, dict(export='xlsx', page=2)).content)) as book:
            self.assertIn(b'FF14532D', book.read('xl/styles.xml'))
            sheet = book.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'12345678000299', sheet)
            self.assertIn(b'Parceiro Z29', sheet)
            self.assertIn(b'Parceiro Agro', sheet)
            self.assertNotIn(b'Apenas prim', sheet)
            self.assertIn(self.sale.reference.encode(), book.read('xl/worksheets/sheet2.xml'))
        self.assertEqual(AgroPayment.objects.count(), 1)
        self.assertEqual(FinancialEntry.objects.count(), 1)
        self.assertFalse(AgroClosing.objects.exists())
        self.assertEqual(self.client.post(monthly, {}).status_code, 405)
        for params in [dict(month='2025-12'), dict(month='9999-01'), dict(export='txt'), dict(status='unknown'),
                       dict(payee=[person.pk, person.pk]), dict(payee=2**64), dict(mine=['0','1'])]:
            self.assertEqual(self.client.get(monthly, params).status_code, 400)
        for context in ('1', 'group'):
            self.select(context)
            self.assertEqual(self.client.get(monthly, dict(export='xlsx')).status_code, 403)

    def test_portfolio_closed_and_group(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.commissions.models import AgroClosing, AgroPartner
        month = (timezone.localdate().replace(day=1) - timedelta(days=1)).replace(day=1)
        for name, amount in [('A crédito', 10), ('B débito', -3)]:
            person = AgroPartner.objects.create(name=name)
            snapshot = dict(opening=str(amount), positive='0', negative='0', paid='0', balance=str(amount),
                            lines=[], end=(month + timedelta(days=27)).isoformat())
            AgroClosing.objects.create(partner=person, month=month, actor=self.actor, snapshot=snapshot)
        AgroPartner.objects.create(name='Outra prévia')
        url = reverse('agro_commission_monthly')
        query = dict(month=month.strftime('%Y-%m'))
        page = self.client.get(url, dict(query, status='closed'))
        self.assertEqual(len(page.context['page']), 2)
        self.assertEqual(page.context['totals']['due'], 10)
        self.assertEqual(page.context['totals']['debt'], 3)
        self.assertEqual(self.client.get(url, dict(query, status='debt')).context['totals']['due'], 0)
        self.assertEqual(self.client.get(url, dict(query, payee=person.pk)).context['totals']['debt'], 3)
        self.assertEqual(self.client.get(url, dict(query, status='preview')).context['page'].paginator.count, 1)
        self.select('group')
        rows = self.client.get(reverse('group_commissions'), query).context['groups'][1][1]
        self.assertEqual([(r[2], r[3]) for r in rows], [(10, 0), (0, 3), (0, 0)])

    def test_portfolio_personal_permissions(self):
        from io import BytesIO
        from zipfile import ZipFile
        from apps.commissions.models import AgroProfile
        grant = UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_own_commissions': True})
        person = self.register_agro(user=self.operator.pk)
        self.commission_sale()
        self.receive_agro(100)
        self.client.force_login(self.operator)
        self.select('2')
        url = reverse('agro_commission_monthly')
        self.assertContains(self.client.get(reverse('agro_commission_mine')), url + '?mine=1')
        for dual in (False, True):
            if dual:
                grant.rules['core.manage_commissions'] = True
                grant.save()
                self.assertContains(self.client.get(url), self.sale.reference)
            else:
                self.assertNotContains(self.client.get(url), self.sale.reference)
                self.assertEqual(self.client.get(self.partner_url).status_code, 403)
            page = self.client.get(url, dict(mine=1))
            self.assertContains(page, person.name)
            self.assertNotContains(page, self.sale.reference)
            self.assertNotContains(page, 'Fechamento e demonstrativos')
            self.assertNotContains(page, 'id_payee')
            self.assertEqual(self.client.get(url, dict(mine=1, payee=self.plan.rule.partner_id,
                                                       export='pdf')).status_code, 400)
            with ZipFile(BytesIO(self.client.get(url, dict(export='xlsx', mine=1)).content)) as book:
                self.assertNotIn(b'Parceiro Agro', book.read('xl/worksheets/sheet1.xml'))
                self.assertNotIn(self.sale.reference.encode(), book.read('xl/worksheets/sheet2.xml'))
        AgroProfile.objects.filter(partner=person).update(active=False)
        self.assertEqual(self.client.get(url, dict(mine=1, export='pdf')).status_code, 404)

    def test_portfolio_personal_sale_without_financial_data(self):
        from decimal import Decimal
        from io import BytesIO
        from zipfile import ZipFile
        UserCompanyAccess.objects.create(user=self.operator, company_id=2,
            rules={'core.view_own_commissions': True})
        self.register_agro(name='Parceiro Agro', user=self.operator.pk)
        self.commission_sale()
        self.receive_agro(50)
        self.client.post(self.partner_url, dict(sales_company=2, action='pay', reason='Motivo interno',
                                               amount='1.00', key=uuid4()))
        self.client.force_login(self.operator)
        self.select('2')
        url = reverse('agro_commission_monthly')
        page = self.client.get(url)
        self.assertContains(page, self.sale.reference)
        self.assertEqual(page.context['totals']['due'], Decimal('2.50'))
        self.assertNotContains(page, 'Motivo interno')
        self.assertNotContains(page, 'Principal')
        self.assertNotContains(page, self.receivable)
        with ZipFile(BytesIO(self.client.get(url, dict(export='xlsx')).content)) as book:
            sheet = book.read('xl/worksheets/sheet2.xml')
            self.assertIn(self.sale.reference.encode(), sheet)
            self.assertNotIn(b'Principal', sheet)
            self.assertNotIn(b'Motivo interno', sheet)
        route = reverse('agro_commission_closing', args=[self.plan.rule.partner_id])
        self.assertEqual(self.client.get(route, dict(export='pdf', report_type='audit')).status_code, 403)

    def test_portfolio_title_category_and_receipt_permissions(self):
        from apps.commissions.models import AgroProfile
        self.commission_payable()
        self.bind_commission()
        self.assertContains(self.client.get(self.partner_url), self.bill_url)
        edit = reverse('agro_commission_edit', args=[self.plan.rule.partner_id])
        denied = self.client.post(edit, dict(sales_company=2, kind='EMPLOYEE', active='on',
            revision=0, reason='Troca de categoria'))
        self.assertFormError(denied.context['form'], None,
            'Concilie o título de comissão em aberto antes de trocar a categoria.')
        self.assertFalse(AgroProfile.objects.exists())
        detail = reverse('agro_commission_detail', args=[self.plan.pk])
        self.assertContains(self.client.get(detail), self.receivable)
        UserCompanyAccess.objects.create(user=self.operator, company_id=2, rules={'core.manage_commissions': True})
        self.client.force_login(self.operator)
        self.select('2')
        self.assertNotContains(self.client.get(self.partner_url), self.bill_url)
        self.assertNotContains(self.client.get(detail), self.receivable)
        self.assertEqual(self.client.get(self.receivable).status_code, 403)

    def test_portfolio_bulk_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from django.utils import timezone
        from apps.commissions.agro_closing import portfolio
        from apps.commissions.models import AgroPartner
        from apps.inventory.services import domain_lock
        self.commission_sale()
        self.receive_agro(100)
        domain_lock()
        month = timezone.localdate().replace(day=1)
        with CaptureQueriesContext(connection) as first:
            portfolio(AgroPartner.objects.all(), month)
        for i in range(35):
            AgroPartner.objects.create(name=f'Extra {i}')
        with self.assertNumQueries(len(first)):
            rows = portfolio(AgroPartner.objects.all(), month)
        self.assertEqual(len(rows), 36)
        self.assertEqual(sum(r['due'] for r in rows), 7)


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class AgroAssignmentConcurrency(ManualAgroSetup, TransactionTestCase):
    def test_one_plan_for_two_submissions(self):
        from concurrent.futures import ThreadPoolExecutor
        from decimal import Decimal
        from threading import Barrier
        from django.contrib.auth import get_user_model
        from django.core.exceptions import ValidationError
        from django.db import close_old_connections, connections
        from apps.accounts.company_context import CompanyScope
        from apps.commissions.agro_assignment import assign, version
        from apps.commissions.models import AgroPartner, AgroPlan, AgroProfile, AgroRule
        from .models import SaleCorrection
        partner = AgroPartner.objects.create(name='Parceiro concorrente')
        AgroProfile.objects.create(partner=partner, kind='PARTNER_PROFIT', percent=10)
        self.create()
        self.assertRedirects(self.client.post(self.detail, self.post), self.detail)
        self.sale.refresh_from_db()
        registry = version()
        gate = Barrier(2)

        def submit(amount):
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=self.actor.pk)
                actor._mvet_company_scope = CompanyScope((2,))
                gate.wait(timeout=10)
                assign(actor, self.sale.pk, key=uuid4(), revision=self.sale.revision, registry=registry,
                       partner_id=partner.pk, rate=None, override_total=Decimal(amount),
                       installments=[(self.sale.date, Decimal('100'))], reason='Acordo posterior')
                return True
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(submit, [5, 6]), [True, False])
        self.assertEqual((AgroRule.objects.count(), SaleCorrection.objects.count()), (1, 1))
        self.sale.refresh_from_db()
        self.assertEqual(AgroPlan.objects.get().original, self.sale.commission)
        self.assertFalse(FinancialTitle.objects.exists())
