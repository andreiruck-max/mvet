from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4
from django.test import TestCase
from apps.sales.taxes import change_rate
from apps.sales.models import SaleCorrection
from .tests import Fixture
from . import services as s
from .models import Entry, Payment, Allocation


class ProfitCommissionTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.payee.kind='PARTNER_PROFIT'
        self.payee.save()

    def tax(self, rate, start=None):
        latest=self.rule.changes.order_by('-pk').first()
        return change_rate(actor=self.actor,rule_id=self.rule.pk,rate=D(rate),
            effective_from=start or self.today,base='REVENUE',reason='Alíquota corrigida',revision=latest.pk if latest else 0)

    def test_profit_excludes_own_commission_and_equal_installments_conserve_cents(self):
        before=self.sale.contribution+self.sale.commission
        plan=self.plan(installments=[(self.today,D('300')),(self.today,D('650'))])
        self.assertEqual(plan.basis,'PROFIT')
        self.assertEqual(plan.base,D('877.50'))
        self.assertEqual(plan.total,D('43.88'))
        self.assertEqual([i.forecast for i in plan.installments.all()],[D('21.94'),D('21.94')])
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.contribution,before-plan.total)
        self.receipt(plan,'300');self.receipt(plan,'650',index=1)
        self.assertEqual(s.total(Entry.objects.all(),'released'),plan.total)
        self.assertEqual(Entry.objects.first().terms['basis'],'PROFIT')

    def test_tax_changes_paid_plan_create_positive_negative_adjustments_without_rewriting_payment(self):
        plan=self.plan();self.receipt(plan);self.receipt(plan,index=1)
        paid=self.payment(str(plan.total))
        allocations=list(Allocation.objects.values_list('pk','amount'))
        old_events=list(Entry.objects.values_list('pk','released','terms'))
        _,count=self.tax('10');self.assertEqual(count,1)
        plan.refresh_from_db();self.sale.refresh_from_db()
        self.assertEqual(plan.base,D('830.00'));self.assertEqual(plan.total,D('41.50'))
        self.assertEqual(self.sale.commission,plan.total)
        self.assertEqual(s.balance(self.payee),D('-2.38'))
        self.assertIn('Alteração da alíquota de imposto período',Entry.objects.last().command.reason)
        self.tax('0');plan.refresh_from_db()
        self.assertEqual(plan.total,D('46.25'));self.assertEqual(s.balance(self.payee),D('2.37'))
        paid.refresh_from_db();self.assertEqual(paid.amount,D('43.88'));self.assertEqual(Payment.objects.count(),1)
        self.assertEqual(list(Allocation.objects.values_list('pk','amount')),allocations)
        for pk,amount,terms in old_events:
            event=Entry.objects.get(pk=pk);self.assertEqual((event.released,event.terms),(amount,terms))
        events=Entry.objects.count();self.tax('0');self.assertEqual(Entry.objects.count(),events)

    def test_unreceived_plan_revalues_forecast_without_releasing_payment(self):
        plan=self.plan();self.tax('10');plan.refresh_from_db()
        self.assertEqual(plan.total,D('41.50'));self.assertFalse(Entry.objects.exists())
        from .selectors import monthly
        report = monthly(self.actor, self.today, self.payee)[0][0]
        self.assertEqual(report['adjustments'][0][6:10], [D('43.88'), D('41.50'), 0, 0])
        self.assertEqual(report['total'], 0)

    def test_manual_total_is_preserved_and_loss_earns_zero(self):
        plan=self.plan(override_total=D('30'));self.tax('100');plan.refresh_from_db()
        self.assertEqual(plan.base,0);self.assertEqual(plan.total,30)
        s.adjust(actor=self.actor,plan_id=plan.pk,revision=plan.revision,rate=D('5'),override_total=None,key=uuid4(),reason='Retirar valor fixo')
        plan.refresh_from_db();self.assertEqual(plan.total,0)

    def test_cancel_paid_plan_compensates_and_recovery_restores(self):
        from apps.sales.services import cancel
        from apps.sales.recovery import recover_sale
        plan=self.plan();self.receipt(plan);self.receipt(plan,index=1);self.payment(str(plan.total))
        self.sale.refresh_from_db()
        cancel(actor=self.actor,sale_id=self.sale.pk,reason='Devolução integral da NF')
        self.assertEqual(s.balance(self.payee),-plan.total)
        self.assertIn('Devolução integral',Entry.objects.last().command.reason)
        self.sale.refresh_from_db()
        recover_sale(actor=self.actor,sale_id=self.sale.pk,revision=self.sale.revision,key=uuid4(),reason='Cancelamento incorreto',fees=self.sale.fees)
        self.assertEqual(s.balance(self.payee),0)

    def test_category_change_is_explicit_and_audited_for_existing_plans(self):
        self.payee.kind='PARTNER';self.payee.save();plan=self.plan()
        self.assertEqual(plan.basis,'PRODUCTS');self.assertEqual(plan.total,45)
        self.receipt(plan);self.receipt(plan,index=1);self.payment('45')
        s.configure(actor=self.actor,pk=self.payee.pk,data=dict(name=self.payee.name,kind='PARTNER_PROFIT',user=self.employee,default_rate=D('5'),active=True))
        plan.refresh_from_db();self.assertEqual(plan.basis,'PROFIT');self.assertEqual(plan.total,D('43.88'))
        self.assertEqual(s.balance(self.payee),D('-1.12'))
        self.assertTrue(SaleCorrection.objects.filter(sale=self.sale,reason__contains='categoria').exists())

    def test_effective_period_excludes_sales_before_start(self):
        plan=self.plan();self.tax('20',self.today+timedelta(days=1));plan.refresh_from_db()
        self.assertEqual(plan.total,D('43.88'))
        self.tax('10',self.today-timedelta(days=1));plan.refresh_from_db()
        self.assertEqual(plan.total,D('41.50'))

    def test_cost_correction_rebalances_and_retry_is_idempotent(self):
        from apps.sales.cost_corrections import correct_cost
        plan=self.plan();self.receipt(plan);self.receipt(plan,index=1)
        self.sale.refresh_from_db();revision=self.sale.revision;key=uuid4()
        args=dict(actor=self.actor,sale_id=self.sale.pk,revision=revision,key=key,reason='Custo conferido',costs={self.sale.items.get().pk:D('10')})
        correct_cost(**args);plan.refresh_from_db()
        self.assertEqual(plan.total,D('43.38'))
        count=Entry.objects.count();correct_cost(**args)
        self.assertEqual(Entry.objects.count(),count)

    def test_three_equal_commissions_and_partial_receipt_conserve_cents(self):
        plan=self.plan(installments=[(self.today,D('100')),(self.today,D('350')),(self.today,D('500'))])
        self.assertEqual([i.forecast for i in plan.installments.all()],[D('14.63'),D('14.62'),D('14.63')])
        self.receipt(plan,'25');self.assertEqual(s.balance(self.payee),D('3.66'))
        self.receipt(plan,'75');self.receipt(plan,'350',index=1);self.receipt(plan,'500',index=2)
        self.assertEqual(s.balance(self.payee),plan.total)

    def test_recovery_with_changed_fees_revalues_profit_and_preserves_retry(self):
        from apps.sales.services import cancel
        from apps.sales.recovery import recover_sale
        plan=self.plan();self.receipt(plan);self.receipt(plan,index=1)
        cancel(actor=self.actor,sale_id=self.sale.pk,reason='Cancelamento incorreto')
        self.sale.refresh_from_db()
        args=dict(actor=self.actor,sale_id=self.sale.pk,revision=self.sale.revision,key=uuid4(),reason='Recuperar e conferir taxas',fees=D('13'))
        recover_sale(**args);plan.refresh_from_db()
        self.assertEqual(plan.total,D('43.38'));self.assertEqual(s.balance(self.payee),plan.total)
        count=Entry.objects.count();recover_sale(**args);self.assertEqual(Entry.objects.count(),count)


class PartnerStatementTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        self.payee.kind = 'PARTNER_PROFIT'
        self.payee.save(update_fields=['kind'])
        self.plan_obj = self.plan(installments=[(self.today,D('300')),(self.today,D('650'))])

    def statement(self, actor):
        from .selectors import monthly
        return monthly(actor, self.today, self.payee)

    def test_open_partial_paid_and_reversed_installments(self):
        rows, _, _, _ = self.statement(self.actor)
        sale, = rows[0]['partner_sales']
        self.assertEqual((sale['full'],sale['partial'],sale['count'],sale['pending']), (0,0,2,0))
        self.assertIn(self.product.name,sale['products'])
        self.assertEqual(sale['costs'], D('24'))
        self.assertEqual(sale['value'] - sale['costs'] - sale['tax'], sale['profit'])
        self.assertEqual((sale['value'],sale['base'],sale['profit']), (950,D('877.50'),D('877.50')))
        self.receipt(self.plan_obj,'300')
        partial = self.receipt(self.plan_obj,'325',index=1)
        self.payment('10')
        rows, events, start, end = self.statement(self.actor)
        sale, = rows[0]['partner_sales']
        self.assertEqual((sale['count'],sale['full'],sale['partial']), (2,1,1))
        self.assertEqual((sale['released'],sale['paid'],sale['pending']),
                         (D('32.91'),10,D('22.91')))
        first,second = sale['parts']
        self.assertEqual((first['forecast'],first['paid'],first['pending']), (D('21.94'),10,D('11.94')))
        self.assertEqual((second['forecast'],second['released'],second['pending']), (D('21.94'),D('10.97'),D('10.97')))
        self.assertEqual(rows[0]['total'], sale['pending'])
        from .exports import datasets, render_pdf
        from apps.reporting.test_pdf_layout import render_with_text
        sale_sheet = datasets(rows, events, [], start, end)
        part_sheet, *_, closing_sheet = sale_sheet.sections
        self.assertEqual(closing_sheet.rows[0][1:6] + closing_sheet.rows[0][-1:], [950, 625, 325, D('43.88'), D('32.91'), D('22.91')])
        self.assertEqual((len(sale_sheet.rows), len(part_sheet.rows)), (2, 2))
        self.assertEqual(sale_sheet.rows[0][sale_sheet.headers.index('Comissão a receber')], D('22.91'))
        content, drawn = render_with_text(render_pdf,rows,events,[],start,end,'MVet')
        self.assertTrue(content.startswith(b'%PDF-'))
        self.assertTrue(any('R$ 22,91' in t for _,t in drawn))
        from django.urls import reverse
        self.client.force_login(self.actor)
        page = self.client.get(reverse('commission_monthly'),{'month':self.today.strftime('%Y-%m')})
        self.assertContains(page,'Comissão da parcela')
        self.assertContains(page, 'Lucro / base')
        self.assertContains(page, 'Total vendido no período')
        s.reverse_receipt(actor=self.actor,entry_id=partial.pk,date=self.today,key=uuid4(),reason='Estorno teste')
        sale, = self.statement(self.actor)[0][0]['partner_sales']
        self.assertEqual((sale['full'],sale['partial'],sale['pending']), (1,0,D('11.94')))

    def test_own_report_hides_restricted_economic_detail_in_all_formats(self):
        from .exports import datasets, render_pdf
        from apps.reporting.test_pdf_layout import render_with_text
        from django.urls import reverse
        rows, events, start, end = self.statement(self.employee)
        self.assertEqual(len(rows),1)
        self.assertFalse(rows[0]['show_partner_costs'])
        self.assertNotIn('costs', rows[0]['partner_sales'][0])
        sheet = datasets(rows, events, [], start, end)
        self.assertNotIn('Custos', sheet.headers)
        _, drawn = render_with_text(render_pdf,rows,events,[],start,end,'MVet')
        self.assertFalse(any(t == 'Custos' for _,t in drawn))
        self.client.force_login(self.employee)
        response = self.client.get(reverse('commission_monthly'))
        self.assertContains(response,'Comissão da parcela')
        self.assertNotContains(response, '>Custos<')

    def test_negative_profit_manual_override_and_cancellation(self):
        from apps.sales.taxes import change_rate
        from apps.sales.services import cancel
        s.adjust(actor=self.actor, plan_id=self.plan_obj.pk, revision=self.plan_obj.revision,
                 rate=D(5),override_total=D('30'),key=uuid4(),reason='Total manual')
        change_rate(actor=self.actor, rule_id=self.rule.pk, rate=D(100),effective_from=self.today,
                    base='REVENUE',reason='Tributo de teste',revision=0)
        sale, = self.statement(self.actor)[0][0]['partner_sales']
        self.assertLess(sale['profit'],0)
        self.assertEqual((sale['base'],sale['forecast'],sale['manual']), (0,30,True))
        self.assertEqual([p['forecast'] for p in sale['parts']], [15,15])
        self.sale.refresh_from_db()
        cancel(actor=self.actor,sale_id=self.sale.pk,reason='Cancelamento teste')
        sale, = self.statement(self.actor)[0][0]['partner_sales']
        self.assertEqual((sale['forecast'],sale['pending'],sale['cancelled']), (0,0,True))
        self.assertEqual([value for _, value in self.statement(self.actor)[0][0]['closing']], [0, 0, 0, 0, 0])

    def test_closing_distinguishes_sales_receipts_and_outstanding_across_months(self):
        from unittest.mock import patch
        from .selectors import monthly
        next_month = (self.today.replace(day=28) + timedelta(days=4)).replace(day=1)
        def totals(month):
            row, = monthly(self.actor, month, self.payee)[0]
            return [amount for _, amount in row['closing']]

        # An earlier open sale still belongs to the portfolio even without any event.
        self.assertEqual(totals(next_month), [0, 0, 950, 0, 0])
        first = self.receipt(self.plan_obj, '300')
        with patch('django.utils.timezone.localdate', return_value=next_month):
            self.receipt(self.plan_obj, '325', index=1, date=next_month)
            s.reverse_receipt(actor=self.actor, entry_id=first.pk, date=next_month,
                              key=uuid4(), reason='Estorno no mês seguinte')
        self.assertEqual(totals(self.today), [950, 300, 650, D('43.88'), D('21.94')])
        self.assertEqual(totals(next_month), [0, 25, 625, 0, D('-10.97')])

    def test_second_of_four_installments_repeats_sale_with_only_monthly_commission(self):
        from unittest.mock import patch
        from .selectors import monthly
        from .exports import datasets
        sale = self.confirmed(invoice_number='QUATRO', products_amount=D(400),
                              discount=D(0), shipping_received=D(0))
        plan = self.plan(sale_id=sale.pk, installments=[(self.today, D(100))] * 4,
                         override_total=D(40))
        month = (self.today.replace(day=28) + timedelta(days=4)).replace(day=1)
        self.receipt(plan, '100')
        with patch('django.utils.timezone.localdate', return_value=month):
            self.receipt(plan, '100', index=1, date=month)
        for date, number in [(self.today, '1/4'), (month, '2/4')]:
            rows, events, start, end = monthly(self.actor, date, self.payee)
            sheet = datasets(rows, events, [], start, end, 'sales_received')
            record, = sheet.rows
            values = dict(zip(sheet.headers, record))
            self.assertEqual(values['Venda'], sale.reference)
            self.assertEqual(values['Parcelas com recebimento no mês'], number)
            self.assertEqual(values['Recebido no período'], 100)
            self.assertEqual(values['Comissão liberada no período'], 10)

    def test_old_sale_historical_terms_and_receipts_in_two_later_months(self):
        from unittest.mock import patch
        from .selectors import monthly
        from .exports import datasets
        self.payee.kind = 'REP'
        self.payee.save(update_fields=['kind'])
        sale = self.confirmed(invoice_number='HIST', products_amount=D(1000),
                              discount=D(100), shipping_received=D(50))
        plan = self.plan(sale_id=sale.pk)
        self.payee.kind = 'PARTNER_PROFIT'
        self.payee.save(update_fields=['kind'])
        first_day = (self.today.replace(day=28) + timedelta(days=4)).replace(day=1)
        following = (first_day.replace(day=28) + timedelta(days=4)).replace(day=1)
        with patch('django.utils.timezone.localdate', return_value=following):
            self.receipt(plan, date=first_day)
            self.receipt(plan, index=1, date=following)
        rows, events, start, end = monthly(self.actor, first_day, self.payee)
        row, = rows
        historical, = [record for record in row['partner_sales'] if record['plan_id'] == plan.pk]
        self.assertEqual((historical['basis'], historical['base']), ('PRODUCTS', 900))
        self.assertEqual((historical['month_received'], historical['month_released']), (475, D('22.50')))
        self.assertEqual((row['released'], row['total']), (D('22.50'), D('22.50')))
        sheet = datasets(rows, events, [], start, end, 'parts_received')
        self.assertEqual(len(sheet.rows), 1)
        self.assertEqual(sheet.rows[0][sheet.headers.index('Venda')], sale.reference)
        closing, = sheet.sections
        self.assertEqual(closing.rows[0][closing.headers.index('Total vendido no período')], 0)
        self.assertEqual(closing.rows[0][closing.headers.index('Comissão liberada no período')], D('22.50'))
        later = monthly(self.actor, following, self.payee)[0][0]
        self.assertEqual((later['released'], later['total']), (D('22.50'), 45))

    def test_previous_receipts_stay_out_even_if_due_or_commission_paid_this_month(self):
        from unittest.mock import patch
        from .selectors import monthly
        from .exports import datasets, render_pdf
        from apps.reporting.test_pdf_layout import render_with_text

        month = (self.today.replace(day=28) + timedelta(days=4)).replace(day=1)
        prior_sale = self.confirmed(invoice_number='ANTIGA', products_amount=D(950),
                                    discount=D(0), shipping_received=D(0))
        prior = self.plan(sale_id=prior_sale.pk, installments=[(month, D(950))], override_total=D(25))
        self.receipt(prior, '950')
        self.payment('15')
        self.receipt(self.plan_obj, '300')
        with patch('django.utils.timezone.localdate', return_value=month):
            self.payment('10', date=month)
            current = self.receipt(self.plan_obj, '650', index=1, date=month)
        rows, events, start, end = monthly(self.actor, month, self.payee)
        row, = rows
        received_sales = dict(row['receipt_groups'])['Recebidas']
        self.assertEqual([sale['reference'] for sale in received_sales], [self.sale.reference])
        self.assertEqual(received_sales[0]['receipt_progress'], '2 de 2')
        for section in ('', 'parts_received'):
            report = datasets(rows, events, [], start, end, section)
            parts = report if section else report.sections[0]
            self.assertEqual(len(parts.rows), 1)
            part, = parts.rows
            self.assertEqual(part[parts.headers.index('Parcela')], 2)
            self.assertEqual(part[parts.headers.index('Último recebimento')], month)
            closing = report.sections[-1]
            self.assertEqual(closing.rows[0][closing.headers.index('Comissão liberada no período')], current.released)
            self.assertEqual(closing.rows[0][-1], self.plan_obj.total)
        _, drawn = render_with_text(render_pdf, rows, events, [], start, end, 'MVet')
        self.assertFalse(any(prior_sale.reference in text for _, text in drawn))
        self.assertTrue(any(month.strftime('%d/%m/%Y') in text for _, text in drawn))
        self.client.force_login(self.actor)
        from django.urls import reverse
        page = self.client.get(reverse('commission_monthly'), {'month': month.strftime('%Y-%m')})
        self.assertNotContains(page, prior_sale.reference)
        self.assertContains(page, 'Receb. ' + month.strftime('%d/%m/%Y'))

    def test_open_balance_uses_installments_even_after_discount_revision(self):
        from apps.sales.corrections import correct_sale, FIELDS
        self.receipt(self.plan_obj, '300')
        self.sale.refresh_from_db()
        values = {field: getattr(self.sale, field) for field in FIELDS}
        values['discount'] = D('200')
        correct_sale(actor=self.actor, sale_id=self.sale.pk, revision=self.sale.revision,
                     key=uuid4(), reason='Desconto corrigido', values=values)
        row, = self.statement(self.actor)[0]
        self.assertEqual([value for _, value in row['closing']][:3], [850, 300, 650])

    def test_receipt_groups_include_partial_first_installment_and_net_reversals(self):
        from .exports import datasets, render_pdf
        from apps.reporting.test_pdf_layout import render_with_text
        from django.urls import reverse
        paid_sale = self.confirmed(invoice_number='INTEGRAL', products_amount=D('1000'),
                                   discount=D('100'), shipping_received=D('50'))
        paid = self.plan(sale_id=paid_sale.pk)
        self.receipt(paid)
        last = self.receipt(paid, index=1)
        open_sale = self.confirmed(invoice_number='ABERTA', date=self.today - timedelta(days=1),
                                   products_amount=D('1000'),
                                   discount=D('100'), shipping_received=D('50'))
        self.plan(sale_id=open_sale.pk)
        self.receipt(self.plan_obj, '1')
        rows, events, start, end = self.statement(self.actor)
        groups = rows[0]['receipt_groups']
        self.assertEqual([(label, [s['reference'] for s in sales]) for label, sales in groups], [
            ('Recebidas', [self.sale.reference, paid_sale.reference]),
            ('A receber', [open_sale.reference, self.sale.reference]),
        ])
        sale_sheet = datasets(rows, events, [], start, end)
        self.assertEqual(sale_sheet.rows[0][sale_sheet.headers.index('Parcelas recebidas')], '0 de 2 · Parcial')
        self.assertEqual([r[-1] for r in sale_sheet.rows], [label for label, sales in groups for sale in sales])
        self.assertEqual([r[-1] for r in sale_sheet.sections[0].rows],
                         ['Recebidas'] * 2 + ['A receber'] * 4)
        _, drawn = render_with_text(render_pdf, rows, events, [], start, end, 'MVet')
        self.assertEqual([line for _, line in drawn if line in ('Vendas recebidas', 'Vendas a receber')],
                         [f'Vendas {label.lower()}' for label, _ in groups])
        self.client.force_login(self.actor)
        html = self.client.get(reverse('commission_monthly')).content.decode()
        positions = [html.index(f'<h3>Vendas {label.lower()}') for label, _ in groups]
        self.assertEqual(positions, sorted(positions))
        s.reverse_receipt(actor=self.actor, entry_id=last.pk, date=self.today, key=uuid4(), reason='Estorno')
        groups = dict(self.statement(self.actor)[0][0]['receipt_groups'])
        self.assertIn(paid_sale.reference, [r['reference'] for r in groups['Recebidas']])
        self.assertIn(paid_sale.reference, [r['reference'] for r in groups['A receber']])

    def test_subcent_cost_does_not_repeat_profit(self):
        from apps.sales.cost_corrections import correct_cost
        from .exports import render_pdf
        from apps.reporting.test_pdf_layout import render_with_text
        from django.urls import reverse
        self.sale.refresh_from_db()
        correct_cost(actor=self.actor, sale_id=self.sale.pk, revision=self.sale.revision, key=uuid4(),
                     reason='CMV fracionado', costs={self.sale.items.get().pk: D('5.001')})
        self.sale.refresh_from_db()
        rows, events, start, end = self.statement(self.actor)
        sale, = rows[0]['partner_sales']
        self.assertNotEqual(self.sale.contribution + self.sale.commission, sale['base'])
        self.assertEqual(sale['profit'], sale['base'])
        _, drawn = render_with_text(render_pdf, rows, events, [], start, end, 'MVet')
        self.assertFalse(any(line.startswith('Lucro 8') for _, line in drawn))
        self.client.force_login(self.actor)
        self.assertNotContains(self.client.get(reverse('commission_monthly')), '<em>Lucro ')

    def test_four_export_sections_include_whole_closing_and_customer(self):
        from unittest.mock import patch
        from django.urls import reverse
        from apps.reporting.test_pdf_layout import render_with_text
        from .exports import render_pdf
        from .partner_statement import REPORT_TYPES
        self.receipt(self.plan_obj, '300')
        self.receipt(self.plan_obj, '200', index=1)
        self.payment('10')
        received_sale = self.confirmed(invoice_number='INTEGRAL', date=self.today - timedelta(days=1),
                                       products_amount=D('90'), discount=D('0'), shipping_received=D('0'))
        paid = self.plan(sale_id=received_sale.pk, customer='Cliente anterior', installments=[(self.today, D('90'))])
        self.receipt(paid, '90')
        rows, events, start, end = self.statement(self.actor)
        self.client.force_login(self.actor)
        url = reverse('commission_monthly')
        expected_sales = {'sales_received': [received_sale.reference, self.sale.reference], 'sales_open': [self.sale.reference],
                          'parts_received': [received_sale.reference, self.sale.reference], 'parts_open': [self.sale.reference]}
        for section, title in REPORT_TYPES[1:]:
            with self.subTest(section=section):
                with patch('apps.commissions.exports.xlsx', return_value=b'xlsx') as render:
                    response = self.client.get(url, {'export': 'xlsx', 'report_type': section, 'sale_order': '-date'})
                self.assertEqual(response.status_code, 200)
                sheet, _ = render.call_args.args
                self.assertEqual(sheet.title, title)
                self.assertEqual([r[sheet.headers.index('Venda')] for r in sheet.rows], expected_sales[section])
                closing, = sheet.sections
                self.assertEqual(closing.rows[0][1:], [v for _, v in rows[0]['closing'] + rows[0]['settlement']] + [rows[0]['total']])
                if section.startswith('parts_'):
                    self.assertEqual(sheet.rows[-1][sheet.headers.index('Cliente')], 'Cliente sintético')
                if section == 'parts_open':
                    self.assertEqual(sheet.rows[0][sheet.headers.index('Saldo do cliente')], D('450'))
                _, drawn = render_with_text(render_pdf, rows, events, [], start, end, 'MVet', section)
                texts = [line for _, line in drawn]
                self.assertIn(title, texts)
                self.assertIn('Fechamento do período', texts)
                self.assertIn('Cliente sintético' if self.sale.reference in expected_sales[section] else 'Cliente anterior', texts)
                self.assertFalse(any(other in texts for key, other in REPORT_TYPES[1:] if key != section))
        self.assertEqual(self.client.get(url, {'report_type': 'invalid', 'export': 'pdf'}).status_code, 400)

    def test_screen_sort_is_numeric_and_reversible_without_leaking_costs(self):
        from django.urls import reverse
        earlier = self.confirmed(invoice_number='ANTERIOR', date=self.today - timedelta(days=1),
                                 products_amount=D('1000'), discount=D('0'), shipping_received=D('0'))
        self.plan(sale_id=earlier.pk, installments=[(self.today, D('1000'))])
        url = reverse('commission_monthly')
        self.client.force_login(self.actor)
        for order, expected in [('date', [earlier.reference, self.sale.reference]),
                                ('value', [self.sale.reference, earlier.reference]),
                                ('-value', [earlier.reference, self.sale.reference])]:
            response = self.client.get(url, {'sale_order': order, 'part_order': '-amount'})
            _, sales = response.context['rows'][0]['receipt_groups'][0]
            self.assertEqual([sale['reference'] for sale in sales], expected)
            sale = next(s for s in sales if s['plan_id'] == self.plan_obj.pk)
            self.assertEqual([p['amount'] for p in sale['parts']], [650, 300])
        self.client.force_login(self.employee)
        response = self.client.get(url, {'sale_order':'-costs'})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '>Custos<')
