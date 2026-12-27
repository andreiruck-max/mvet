from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.finance import services as finance
from apps.finance.models import FinancialEntry, FinancialTitle
from apps.reporting.selectors import dre
from apps.sales.taxes import change_rate
from . import services as ledger
from .models import Payment
from .selectors import monthly
from .tests import Fixture


def next_month(day):
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


class CompensationTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.payee.kind = 'PARTNER_PROFIT'
        self.payee.save()
        self.contract = self.plan()
        self.receipt(self.contract)
        self.receipt(self.contract, index=1)

    def tax(self, value):
        last = self.rule.changes.order_by('-pk').first()
        change_rate(actor=self.actor, rule_id=self.rule.pk, rate=D(value),
                    effective_from=self.today, base='REVENUE',
                    reason='DAS definitivo', revision=last.pk if last else 0)

    def report(self, date):
        return monthly(self.actor, date, self.payee)[0][0]

    def test_paid_tax_adjustment_and_compensation_across_months(self):
        self.payment('43.88')
        later = next_month(self.today)
        with patch('django.utils.timezone.localdate', return_value=later):
            self.tax('10')
            previous = self.report(self.today)
            self.assertEqual(previous['total'], 0)
            self.assertFalse(previous['adjustments'])
            row, = self.report(later)['adjustments']
            self.assertEqual(row[6:], [D('43.88'), D('41.50'), D('43.88'), D('-2.38'), D('-2.38'), 5, 10, D('47.50')])
            self.assertEqual(dre(dict(start=self.today, end=self.today))['sales']['commission'], D('41.50'))
            self.assertEqual(dre(dict(start=later, end=later))['result'], 0)
            self.assertFalse(FinancialEntry.objects.exists())
        for index, (credit, debt, residual) in enumerate([('1', '2.38', '1.38'), ('5', '1.38', '0')]):
            later = next_month(later)
            with patch('django.utils.timezone.localdate', return_value=later):
                sale = self.confirmed(invoice_number=f'N{index}')
                plan = self.plan(sale_id=sale.pk, installments=[(later, D(95))], override_total=D(credit))
                self.receipt(plan, '95', date=later)
                data = dict(self.report(later)['settlement'])
                self.assertEqual(data['Saldo devedor anterior'], D(debt))
                self.assertEqual(data['Compensações realizadas'], min(D(credit), D(debt)))
                self.assertEqual(data['Saldo devedor a transportar'], D(residual))
                from .statements import project
                people, events, start, end = monthly(self.actor, later, self.payee, 'all', statement_export=True)
                statement = project(people[0], events, start, end, 'payment')
                origins = next(s.rows for s in statement[2] if s.title == 'Compensações de pagamentos')
                self.assertEqual(origins[0][-3:], [D(debt), min(D(credit), D(debt)), D(residual)])
                with self.assertRaises(ValidationError):
                    self.payment(credit, date=later)
        with patch('django.utils.timezone.localdate', return_value=later):
            self.payment('3.62', date=later)
            self.assertEqual(self.report(later)['total'], 0)
            self.assertEqual(dict(self.report(later)['settlement'])['Pagamentos efetuados'], D('3.62'))

    def test_successive_adjustments_and_exports(self):
        self.payment('42')
        self.tax('10')
        self.tax('0')
        self.tax('0')
        row = self.report(self.today)
        self.assertEqual(len(row['adjustments']), 2)
        self.assertEqual(row['total'], D('4.25'))
        self.assertEqual(dict(row['settlement'])['Ajustes positivos'], D('4.75'))
        self.assertEqual(dict(row['settlement'])['Compensações realizadas'], D('0.50'))
        self.client.force_login(self.actor)
        url = reverse('commission_monthly')
        self.assertContains(self.client.get(url), 'DAS definitivo')
        for fmt in ('xlsx', 'pdf'):
            response = self.client.get(url, {'export': fmt, 'report_type': 'sales_received'})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.content.startswith(b'PK' if fmt == 'xlsx' else b'%PDF'))
            if fmt == 'xlsx':
                from io import BytesIO
                from html import unescape
                from zipfile import ZipFile
                with ZipFile(BytesIO(response.content)) as book:
                    self.assertIn('Ajustes de períodos anteriores', unescape(book.read('xl/workbook.xml').decode()))
                    self.assertIn('DAS definitivo', book.read('xl/worksheets/sheet2.xml').decode())
                    self.assertIn('Saldo devedor a transportar', book.read('xl/worksheets/sheet3.xml').decode())
        self.client.force_login(self.employee)
        self.assertNotContains(self.client.get(url), 'Alíquota anterior')

    def test_linked_title_payment_revision_and_reversal(self):
        account = finance.save_account(actor=self.actor, data=dict(
            name='Banco', kind='BANK', opening_date=self.today, opening_balance=D('100')))
        title = finance.create_title(actor=self.actor, key=uuid4(), data=dict(
            category='ACCRUED_COMMISSION', direction='PAY', description='Parceiro',
            date=self.today, due_date=self.today, amount=D('43.88')))
        self.client.force_login(self.actor)
        url = reverse('commission_link_title', args=[self.payee.pk])
        self.assertContains(self.client.get(url), 'Parceiro')
        response = self.client.post(url, {'title': f'{title.pk}:0', 'confirmed': 'on', 'reason': 'Conferido'})
        self.assertEqual(response.status_code, 302)
        with self.assertRaises(ValidationError):
            self.payment('1')

        def settle(amount):
            return finance.settle(actor=self.actor, title_id=title.pk, revision=title.revision,
                                  date=self.today, key=uuid4(), account_id=account.pk,
                                  principal=amount, interest=D(0), discount=D(0), actual=amount)
        settle(D('20'))
        self.tax('10')
        title.refresh_from_db()
        self.assertEqual((title.amount, title.settled, title.remaining), (D('41.50'), 20, D('21.50')))
        self.assertEqual(title.edits.count(), 1)
        self.assertEqual(FinancialEntry.objects.count(), 1)
        op = settle(title.remaining)
        self.tax('15')
        title.refresh_from_db()
        self.assertEqual(title.amount, title.settled)
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(FinancialTitle.objects.count(), 1)
        self.assertEqual(ledger.balance(self.payee), D('-2.37'))
        finance.reverse(actor=self.actor, pk=op.pk, date=self.today, reason='Estorno de teste')
        title.refresh_from_db()
        self.assertEqual(title.remaining, ledger.balance(self.payee))
        self.assertEqual(FinancialEntry.objects.count(), 3)

    def test_partial_release_repeated_tax_and_immediate_next_month_offset(self):
        self.payment('43.88')
        self.tax('10')
        later = next_month(self.today)
        with patch('django.utils.timezone.localdate', return_value=later):
            sale = self.confirmed(invoice_number='PARCIAL')
            plan = self.plan(sale_id=sale.pk, installments=[(later, D(95))])
            self.receipt(plan, '47.50', date=later)
            self.tax('5')
            row = self.report(later)
            changes = {change[2]: change for change in row['adjustments']}
            self.assertEqual(changes['PARCIAL'][9], D('0.11'))
            self.assertEqual(changes['100'][9], D('2.38'))
            self.assertEqual(dict(row['settlement'])['Compensações realizadas'], D('2.38'))
            self.assertEqual(row['total'], D('1.63'))
            self.payment('1.63', date=later)
            self.assertEqual(ledger.balance(self.payee), 0)

    def test_paid_cancellation_and_recovery_preserve_original_payment(self):
        from apps.sales.services import cancel
        from apps.sales.recovery import recover_sale
        self.payment('43.88')
        cancel(actor=self.actor, sale_id=self.sale.pk, reason='Cancelamento')
        self.assertEqual(self.report(self.today)['adjustments'][0][6:10], [D('43.88'), 0, D('43.88'), D('-43.88')])
        self.sale.refresh_from_db()
        recover_sale(actor=self.actor, sale_id=self.sale.pk, revision=self.sale.revision,
                     key=uuid4(), reason='Recuperação', fees=self.sale.fees)
        self.assertEqual(self.report(self.today)['total'], 0)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertFalse(FinancialEntry.objects.exists())

    def test_agro_and_group_cannot_bind_mercadovet_title(self):
        from django.core.exceptions import PermissionDenied
        from apps.accounts.company_context import CompanyScope
        from .obligations import bind
        for scope in (CompanyScope((2,)), CompanyScope((1, 2), group=True)):
            self.actor._mvet_company_scope = scope
            with self.assertRaises(PermissionDenied):
                bind(actor=self.actor, payee_id=self.payee.pk, title_id=1, revision=0, reason='Outra empresa')

    def test_statement_revisions_and_residual(self):
        from .statements import project
        from .statement_pdf import render
        self.payment('43.88')
        self.tax('10')
        self.tax('11')
        rows, events, start, end = monthly(self.actor,self.today,self.payee,'all',statement_export=True)
        report = project(rows[0],events,start,end,'audit')
        sections = {b.title:b for b in report[2]}
        change, = sections['Ajustes consolidados'].rows
        self.assertEqual(change[-3:-1], ['5,0000%','11,0000%'])
        self.assertEqual(change[-1],-rows[0]['debt'])
        self.assertEqual(sections['Compensações de pagamentos'].rows[0][-1],rows[0]['debt'])
        self.assertEqual(len(sections['Revisões individuais'].rows),2)
        self.assertTrue(render([report],'Empresa').startswith(b'%PDF'))
