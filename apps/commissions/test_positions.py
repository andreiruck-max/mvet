from datetime import date
from decimal import Decimal as D
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditLog
from apps.sales.taxes import change_rate
from . import services as ledger
from .models import Entry, Payment
from .selectors import monthly
from .tests import Fixture


def lines(row, key):
    return next((entries for code, _, entries in row['blocks'] if code == key), [])


class MonthlyPositionsTests(Fixture, TestCase):
    def setUp(self):
        self.nov = date(2026, 11, 20)
        self.dec = date(2026, 12, 7)
        clock = patch('django.utils.timezone.localdate', return_value=self.nov)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        super().setUp()
        self.client.force_login(self.actor)
        self.url = reverse('commission_monthly')

    def release(self, invoice, amount):
        day = self.clock.return_value
        sale = self.confirmed(invoice_number=invoice, items=[(self.product.pk, D('0.1'))])
        plan = self.plan(sale_id=sale.pk, installments=[(day, D(95))], override_total=D(amount))
        return self.receipt(plan, '95', date=day)

    def report(self, status='pending'):
        return monthly(self.actor, self.dec, self.payee, status)[0][0]

    def test_november_pairs_and_december_payment_for_older_credits(self):
        plan = self.plan(installments=[(self.nov, D(950))], override_total=D('38'))
        original = self.receipt(plan, '950')
        self.payment('38')
        ledger.reverse_receipt(actor=self.actor, entry_id=original.pk, date=self.nov,
                               key=uuid4(), reason='Correção anterior')
        pair = self.release('PAIR', '3.91')
        from apps.sales.services import cancel
        cancel(actor=self.actor, sale_id=pair.installment.plan.sale_id, reason='Venda cancelada')
        for i, amount in enumerate(('6.68', '1.17', '19.70', '10.45', '161.01')):
            self.release(f'OLD-{i}', amount)
        self.clock.return_value = self.dec
        self.payment('161.01', date=self.dec, period=self.nov)
        current = self.release('CURRENT', '0.30')
        row = self.report()
        self.assertEqual((row['released'], row['paid'], row['prior_paid'], row['previous'], row['total']),
                         (D('0.30'), D('161.01'), D('161.01'), 0, D('0.30')))
        self.assertEqual(dict(row['settlement'])['Saldo credor anterior'], D('161.01'))
        self.assertFalse(lines(row, 'previous') or lines(row, 'debt'))
        self.assertEqual([item.pk for item, *_ in lines(row, 'available')], [current.installment_id])
        self.assertEqual(sum(item[2] for item in lines(self.report('offset'), 'offset')), 38)
        self.assertEqual(len(lines(self.report('reversed'), 'reversed')), 2)
        self.assertTrue(lines(self.report('paid'), 'paid'))
        page = self.client.get(self.url)
        self.assertContains(page, 'CURRENT')
        self.assertNotContains(page, 'OLD-')
        self.assertNotContains(page, 'PAIR')
        self.assertContains(self.client.get(self.url, {'status':'all'}), 'PAIR')
        self.assertEqual(self.client.get(self.url, {'status':'invented'}).status_code, 400)
        self.assertEqual(row['total'], ledger.balance(self.payee))

    def test_november_tax_revision_in_december_and_audited_check(self):
        self.payee.kind = 'PARTNER_PROFIT'
        self.payee.save()
        plan = self.plan()
        self.receipt(plan)
        self.receipt(plan, index=1)
        self.payment('43.88')
        self.clock.return_value = self.dec
        change_rate(actor=self.actor, rule_id=self.rule.pk, rate=D('10'), effective_from=self.nov,
                    base='REVENUE', reason='Alíquota definitiva', revision=0)
        row = self.report('debt')
        self.assertEqual(row['changes'][0][-3:], [D('47.50'), D('95'), D('2.38')])
        self.assertEqual(sum(item[2] for item in lines(row, 'debt')), D('-2.38'))
        self.assertEqual(row['total'], ledger.balance(self.payee))
        self.assertEqual(monthly(self.actor, self.nov, self.payee)[0][0]['total'], 0)
        count = Entry.objects.count()
        url = reverse('commission_check_history')
        for _ in range(2):
            self.assertContains(self.client.post(url), '0 com divergência')
        self.assertEqual(AuditLog.objects.filter(operation='commission_history_check').count(), 2)
        self.assertEqual(Entry.objects.count(), count)
        self.assertEqual(Payment.objects.count(), 1)
        with patch('apps.commissions.review.commission_base', return_value=D('100')):
            self.assertContains(self.client.post(url), '1 com divergência')
        self.client.force_login(self.employee)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertNotContains(self.client.get(self.url), 'Imposto corrigido')

    def test_partially_paid_and_future_are_disjoint(self):
        plan = self.plan()
        self.receipt(plan)
        self.payment('10')
        row = self.report('future')
        self.assertEqual([part.number for part, *_ in lines(row,'future')], [2])
        self.assertEqual(lines(self.report(),'previous')[0][2], D('12.50'))
        self.assertEqual(row['total'], D('12.50'))

    def test_payment_reversal_reopens_credit_without_second_release(self):
        plan = self.plan()
        self.receipt(plan)
        payment = self.payment('22.50')
        self.clock.return_value = self.dec
        ledger.reverse_payment(actor=self.actor, payment_id=payment.pk, date=self.dec,
                               key=uuid4(), reason='Estorno de pagamento')
        self.assertFalse(lines(self.report('paid'), 'paid'))
        self.assertEqual(lines(self.report('reversed'), 'reversed')[0][2], D('-22.50'))
        self.assertEqual(self.report()['total'], D('22.50'))
        self.assertEqual(self.report()['released'], 0)

    def test_exported_positions_follow_selected_filter(self):
        plan = self.plan()
        self.receipt(plan)
        self.payment('10')
        with patch('apps.commissions.exports.xlsx', return_value=b'xlsx') as render:
            response = self.client.get(self.url, {'export':'xlsx', 'status':'future'})
        self.assertEqual(response.status_code, 200)
        report = render.call_args.args[0]
        position, = [s for s in report.sections if s.title == 'Posição por parcela']
        self.assertEqual([(line[1], line[4], line[9]) for line in position.rows],
                         [('Comissões futuras', 2, D('22.50'))])
        self.assertEqual(report.rows[0][-1], D('12.50'))
        self.assertTrue(self.client.get(self.url, {'export':'pdf', 'status':'paid'}).content.startswith(b'%PDF'))

    def test_history_and_closing_require_correct_company(self):
        from django.core.exceptions import PermissionDenied
        from apps.accounts.company_context import CompanyScope
        from .review import check_history
        for scope in (CompanyScope((2,)), CompanyScope((1, 2), group=True)):
            self.actor._mvet_company_scope = scope
            with self.assertRaises(PermissionDenied):
                check_history(self.actor)
            with self.assertRaises(PermissionDenied):
                self.report()
