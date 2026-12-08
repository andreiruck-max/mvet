from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.purchases import services as purchases
from apps.purchases.models import Supplier
from apps.reporting.datasets import build
from apps.reporting.selectors import dre
from apps.reporting.tests import ReportingFixture

from . import services
from .editing import reclassify_title
from .forms import AccountEntryForm, TitleForm
from .models import FinancialEntry, FinancialOperation, FinancialTitle
from .selectors import cash_summary, classification_flow


class ClassificationTests(ReportingFixture, TestCase):
    def test_appropriated_sale_costs_are_recognized_once(self):
        sale = self.confirmed(shipping_paid=D('120'), fees=D('20'), commission=D('15'))
        before = dre(self.period)
        for category, amount in [('SALES_FREIGHT', D('120')), ('ACCRUED_TAX', sale.tax_amount),
                                 ('ACCRUED_COMMISSION', D('15')), ('COMMERCIAL_FEES', D('20'))]:
            self.pay(self.title(category=category, amount=amount))
            row, = classification_flow(**self.period, category=category)
            self.assertEqual((row['paid'], row['payable']), (amount, 0))
        after = dre(self.period)
        self.assertEqual(after['sales']['shipping_paid'], D('120'))
        self.assertEqual(after, before)
        self.assertEqual(cash_summary(**self.period)['actual'], D('845') - sale.tax_amount)

    def test_external_freight_in_inventory_and_carrier_cash(self):
        supplier = Supplier.objects.create(legal_name='Fornecedor sintético')
        order = purchases.save_draft(actor=self.actor, key=uuid4(), data=dict(supplier=supplier,
            document='CT-500', series='', date=self.today, location=self.location, discount=D(0),
            freight=D(0), external_freight=D(500), other_costs=D(0), notes=''),
            items=[(self.product.pk, D(10), D(10))], installments=[(self.today, D(100), '')])
        order = purchases.confirm(actor=self.actor, purchase_id=order.pk, revision=order.revision)
        purchases.receive(actor=self.actor, purchase_id=order.pk, revision=order.revision, date=self.today)
        self.assertEqual(order.items.get().allocated_total, D(600))
        self.assertEqual(order.installments.get().financial_title.amount, D(100))
        before = dre(self.period)
        self.pay(self.title(category='PURCHASE_FREIGHT', amount=D(500)))
        self.assertEqual(dre(self.period), before)
        self.assertEqual(cash_summary(**self.period)['actual'], D(500))

    def test_amortization_interest_and_reversal_by_posting_date(self):
        yesterday = self.today - timedelta(days=1)
        title = self.title(date=yesterday, category='LOAN_PRINCIPAL', amount=D(200))
        op = self.pay(title, interest='12', date=yesterday)
        yesterday_period = dict(start=yesterday, end=yesterday)
        self.assertEqual(dre(yesterday_period)['financial']['expense'], D(12))
        row, = classification_flow(**yesterday_period, category='LOAN_PRINCIPAL')
        self.assertEqual(row['paid'], D(212))
        services.reverse(actor=self.actor, pk=op.pk, date=self.today, reason='Pagamento devolvido')
        row, = classification_flow(**self.period, category='LOAN_PRINCIPAL')
        self.assertEqual((row['paid'], row['received'], row['payable']), (-212, 0, 200))
        self.assertEqual(dre(self.period)['financial']['expense'], -12)

    def test_explicit_choice_and_operational_only_from_origin(self):
        self.client.force_login(self.actor)
        for form in (TitleForm(), AccountEntryForm()):
            self.assertFalse(form['category'].value())
            self.assertNotIn('value="OPERATING"', str(form['category']))
            self.assertIn('<optgroup', str(form['category']))
        for category in ('OPERATING', '', 'inventada'):
            with self.assertRaises(ValidationError):
                self.title(category=category)
            with self.assertRaises(ValidationError):
                services.account_entry(actor=self.actor, account_id=self.account.pk, key=uuid4(),
                    direction='PAY', date=self.today, description='Manual', amount=D(10), category=category)
        data = dict(direction='PAY', description='Manual', date=self.today, due_date=self.today, amount=D(10))
        with self.assertRaises(ValidationError):
            services.create_title(actor=self.actor, key=uuid4(), data=data)
        for submitted in (data, {**data, 'category':'OPERATING'}):
            response = self.client.post(reverse('financial_title_new'), {**submitted, 'key':uuid4()})
            self.assertIn('category', response.context['form'].errors)
        self.assertFalse(FinancialTitle.objects.exists())
        original = self.expense().title
        self.assertEqual(original.category, 'OPERATING')
        self.pay(original)
        self.assertEqual(dre(self.period)['expenses']['OPERATING'], D(10))

    def test_paid_historical_title_reclassified_without_ledger_write(self):
        # A pre-change manual OPERATING title remains readable and unresolved until reviewed.
        title = FinancialTitle.objects.create(description='Documento antigo', direction='PAY',
            date=self.today, due_date=self.today, amount=D(30), category='OPERATING', actor=self.actor)
        self.pay(title)
        title.refresh_from_db()
        self.assertEqual(dre(self.period)['financial']['unresolved'], D(30))
        entries = list(FinancialEntry.objects.values())
        operations = list(FinancialOperation.objects.values())
        balance = cash_summary(**self.period)
        change = dict(pk=title.pk, revision=title.revision, category='FIXED_ASSET', reason='Documento conferido')
        with self.assertRaises(PermissionDenied):
            reclassify_title(actor=self.operator, **change)
        updated = reclassify_title(actor=self.actor, **change)
        with self.assertRaises(ValidationError):
            reclassify_title(actor=self.actor, **change)
        revision = updated.edits.get()
        self.assertEqual((revision.actor, revision.before['category'], revision.after['category']),
                         (self.actor, 'OPERATING', 'FIXED_ASSET'))
        self.assertEqual(list(FinancialEntry.objects.values()), entries)
        self.assertEqual(list(FinancialOperation.objects.values()), operations)
        self.assertEqual(cash_summary(**self.period), balance)
        self.assertEqual(dre(self.period)['financial']['unresolved'], 0)

    def test_reclassify_expense_title_preserves_accrual_and_origin_editor(self):
        expense = self.expense()
        self.pay(expense.title)
        expense.title.refresh_from_db()
        before = dre(self.period)
        self.client.force_login(self.actor)
        response = self.client.post(reverse('financial_title_reclassify', args=[expense.title_id]),
            dict(category='COMMERCIAL_FEES', revision=expense.title.revision, reason='Taxa já apropriada'))
        self.assertEqual(response.status_code, 302)
        expense.title.refresh_from_db()
        self.assertEqual(expense.title.category, 'COMMERCIAL_FEES')
        self.assertEqual(dre(self.period), before)
        self.assertEqual(FinancialEntry.objects.count(), 1)

    def test_period_account_filters_partial_reserved_cash_and_export(self):
        tomorrow = self.today + timedelta(days=1)
        title = self.title(category='CAPITAL_INJECTION', direction='RECEIVE', amount=D(100), due_date=tomorrow)
        services.settle(actor=self.actor, key=uuid4(), title_id=title.pk, account_id=self.account.pk,
            date=tomorrow, principal=D(60), actual=D(60), interest=D(0), discount=D(0), revision=0)
        self.pay(self.title(category='FIXED_ASSET'))
        query = dict(start=tomorrow, end=tomorrow, category='CAPITAL_INJECTION', mode='projected',
                     account=self.account.pk)
        self.client.force_login(self.actor)
        response = self.client.get(reverse('finance'), query)
        self.assertEqual(response.context['totals'], dict(received=60, paid=0, payable=0, receivable=40))
        ds = build('cash', self.actor, query)
        self.assertEqual(ds.rows[0][2:], [0,60,0,40])
        self.assertEqual(len(build('titles', self.actor, query).rows), 1)
        response = self.client.get(reverse('financial_account', args=[self.account.pk]), query)
        self.assertEqual([(e.amount,e.running_balance) for e in response.context['page']], [(60,1050)])
        grouped = build('cash', self.actor, {**query, 'category':'all_classified'})
        self.assertEqual(grouped.sections[0].rows[0][1:], [0,60,0,40])
        for fmt in ('pdf','xlsx'):
            self.assertEqual(self.client.get(reverse('report_export', args=['cash',fmt]), query).status_code, 200)
        self.assertEqual(classification_flow(**self.period, category='CAPITAL_INJECTION'), [])
