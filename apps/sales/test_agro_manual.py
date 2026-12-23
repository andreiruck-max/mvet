from uuid import uuid4

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockBalance, StockMovement
from .models import Sale, SalesChannel, TaxRule
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class ManualAgroTests(Fixture, TestCase):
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

    def receive_agro(self, amount, days=0):
        from datetime import timedelta
        from apps.finance.models import FinancialAccount
        account, _ = FinancialAccount.objects.get_or_create(company_id=2, name='Agro',
            defaults={'kind': 'BANK', 'opening_date': self.sale.date})
        data = dict(action='receive', sales_company='2', key=uuid4(),
                    revision=FinancialTitle.objects.get().revision, date=self.sale.date + timedelta(days=days),
                    principal=amount, interest=0, discount=0, actual=amount, account=account.pk)
        self.assertRedirects(self.client.post(self.receivable, data), self.receivable)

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
