from datetime import timedelta
from unittest.mock import patch
from decimal import Decimal as D
from io import BytesIO
from zipfile import ZipFile
from django.test import TestCase
from django.urls import reverse

from apps.reporting.test_pdf_layout import pages, render_with_text
from .models import Entry, Payment
from .selectors import monthly
from .statement_pdf import render
from .statements import MODES, project, workbook
from .tests import Fixture


class Statements(Fixture,TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.actor)
        self.url = reverse('commission_monthly')

    def report(self,mode='payment',**options):
        rows, events, start, end = monthly(self.actor,self.today,self.payee,'all',statement_export=True)
        return project(rows[0],events,start,end,mode,**options)

    def test_modes_without_movement_and_default_controls(self):
        page = self.client.get(self.url)
        self.assertContains(page,'Demonstrativo para pagamento')
        self.assertContains(page,'id="id_parts" checked')
        for mode in MODES:
            for fmt in ('xlsx','pdf'):
                response = self.client.get(self.url,{'export':fmt,'report_type':mode})
                self.assertEqual(response.status_code,200)
                self.assertTrue(response.content.startswith(b'PK' if fmt=='xlsx' else b'%PDF'))

    def test_partial_receipts_paid_and_open_same_sale(self):
        plan = self.plan()
        self.receipt(plan,'100')
        self.receipt(plan,'375')
        self.payment('10')
        report = self.report()
        _,_,sections = report
        self.assertEqual(sections[-1].rows[-1][-3:], [D('475'),D('22.50'),D('12.50')])
        self.assertEqual(sections[0].rows[-2][1],D('12.50'))
        self.assertNotIn('Produtos vendidos',[b.title for b in sections])
        self.assertNotIn('Previsão mensal',[b.title for b in sections])
        full = self.report('full')[2]
        self.assertEqual(full[-1].rows[0][-2:],[D('475'),D('22.50')])
        self.assertEqual(full[-2].rows[0][-2:],full[-1].rows[0][-2:])
        self.assertNotIn('Parcelas em aberto',[b.title for b in self.report('full',parts=False)[2]])
        audit = self.report('audit')[2]
        self.assertTrue({'Produtos vendidos','Livro do período','Pagamentos e estornos'} <= {b.title for b in audit})
        _,drawn = render_with_text(render,[report],'Empresa')
        self.assertIn((1,'R$ 12,50'),drawn)
        with ZipFile(BytesIO(workbook([report],'Empresa'))) as book:
            self.assertIn(b'12.50',book.read('xl/worksheets/sheet1.xml'))
        for mode in MODES:
            for fmt in ('xlsx','pdf'):
                response = self.client.get(self.url,{'report_type':mode,'export':fmt,'parts':'false'})
                self.assertEqual(response.status_code,200)
        self.assertEqual(Entry.objects.count(),2)
        self.assertEqual(Payment.objects.count(),1)

    def test_multiple_parts_sale_once_and_large_report(self):
        plan = self.plan()
        self.receipt(plan)
        self.receipt(plan,index=1)
        report = self.report()
        table = report[2][-1]
        self.assertEqual([r[5] for r in table.rows[:-1]],[D('950'),None])
        self.assertEqual(self.report(parts=False)[2][-1].rows[0][-3:], [D('950'),D('45'),D('45')])
        table.rows = table.rows[:-1]*75 + table.rows[-1:]
        pdf,drawn = render_with_text(render,[report],'Empresa')
        self.assertGreater(pages(pdf),3)
        self.assertEqual(sum(t=='Cliente sintético' for _,t in drawn),150)
        self.assertIn((pages(pdf),'Total'),drawn)

    def test_previous_sale_in_new_month_and_permissions(self):
        self.payee.kind='PARTNER_PROFIT'
        self.payee.save()
        plan=self.plan()
        later=(self.today.replace(day=28)+timedelta(days=4)).replace(day=1)
        with patch('django.utils.timezone.localdate',return_value=later):
            self.receipt(plan,date=later)
        rows,events,start,end=monthly(self.employee,later,None,'all',statement_export=True)
        report=self.report()
        self.assertNotIn('Recebimentos do período',[s.title for s in report[2]])
        section=project(rows[0],events,start,end,'payment')[2][-1]
        self.assertEqual(section.rows[0][2:4],[self.today,later])
        self.assertNotIn('Custos NF',section.headers)
        self.assertEqual(len(rows),1)
        self.assertFalse(rows[0]['show_partner_costs'])
        self.assertEqual(rows[0]['closing'][0][1],0)
        self.assertGreater(rows[0]['closing'][2][1],0)
        self.assertNotIn('tax',rows[0]['partner_sales'][0])
