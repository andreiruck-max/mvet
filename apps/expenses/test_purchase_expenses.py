from datetime import date, timedelta
from decimal import Decimal as D
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditLog
from apps.finance.models import FinancialTitle, FinancialEntry
from apps.finance.services import settle
from apps.inventory.models import StockMovement
from apps.purchases import services as purchases
from apps.purchases.models import Supplier
from apps.reporting.tests import ReportingFixture
from apps.reporting.selectors import dre
from apps.reporting.datasets import build
from apps.reporting.files import pdf, xlsx
from . import selectors, services
from .models import Expense


class PurchaseExpenseTests(ReportingFixture,TestCase):
    def setUp(self):
        self.clock = patch('django.utils.timezone.localdate', return_value=date(2026,12,2))
        self.clock.start()
        self.addCleanup(self.clock.stop)
        super().setUp()
        root = services.save_category(actor=self.actor,data=dict(code='02',name='Despesas',nature='OPERATING',postable=False))
        self.category = services.save_category(actor=self.actor,data=dict(code='02.06',name='Embalagens',parent=root,nature='OPERATING'))
        self.nov = date(2026,11,21)
        self.dec = date(2026,12,15)
        self.supplier = Supplier.objects.create(legal_name='Fornecedor de embalagens de teste')
        self.client.force_login(self.actor)

    def line(self, amount, category, **extra):
        return dict(product_id=None,name='Embalagens',quantity=D(1),unit_cost=D(amount),
                    moves_stock=False,category_id=category.pk,**extra)

    def invoice(self, lines, amounts):
        return purchases.save_draft(actor=self.actor,key=uuid4(),data=dict(supplier=self.supplier,
            date=self.nov,location=self.location,document='12091',series='2',discount=D(0),
            freight=D(0),other_costs=D(0),notes=''),items=lines,
            installments=[(self.dec+timedelta(days=i*30),D(value),'') for i,value in enumerate(amounts)])

    def test_historical_invoice_and_manual_share_category_then_move_after_receipt(self):
        p = self.invoice([self.line('243.20',self.category)],['243.20'])
        self.assertFalse(selectors.ledger({'origin':'Compra'}))
        purchases.confirm_and_receive(actor=self.actor,purchase_id=p.pk,revision=p.revision,date=self.today)
        item = p.items.get()
        self.expense(amount=D(500), competence=self.nov)
        november = dict(start=self.nov,end=self.nov)
        group, = selectors.expense_report(november)[0]
        self.assertEqual((group['amount'],group['count']), (D('743.20'),2))
        self.assertEqual(dre(november)['expenses']['OPERATING'], D('743.20'))
        dashboard = self.client.get(reverse('dashboard'),november)
        self.assertEqual(dashboard.context['dre']['expenses']['OPERATING'],D('743.20'))
        group, = self.client.get(reverse('dre'),november).context['report']['groups']
        sources = self.client.get(group['url'])
        self.assertEqual(sources.context['total'],D('743.20'))
        self.assertEqual(len(sources.context['page']),2)
        title = p.installments.get().financial_title
        initial = list(FinancialTitle.objects.values_list('pk','amount','date','due_date','settled'))
        stock = StockMovement.objects.count()
        bank = FinancialEntry.objects.count()
        url = reverse('purchase_expense_edit',args=[item.pk])
        form = dict(competence=self.dec, category=self.fin_category.pk, revision=0, reason='Consumo em dezembro')
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(url,form).status_code,403)
        self.client.force_login(self.actor)
        self.assertEqual(self.client.post(url,form).status_code,302)
        self.assertContains(self.client.post(url,form),'outra sessão')
        self.assertEqual(dre(november)['expenses']['OPERATING'],500)
        december = dict(start=self.dec,end=self.dec)
        self.assertEqual(dre(december)['expenses']['FINANCIAL'],D('243.20'))
        self.assertEqual(list(FinancialTitle.objects.values_list('pk','amount','date','due_date','settled')),initial)
        self.assertEqual((FinancialEntry.objects.count(),StockMovement.objects.count(),Expense.objects.count()),(bank,stock,1))
        self.assertEqual(title.date,self.nov)
        log = AuditLog.objects.get(operation='purchase_expense_classification')
        self.assertEqual((log.actor_id,log.before['competence'],log.after['reason']),(self.actor.pk,str(self.nov),form['reason']))
        self.assertEqual(item.category_id,self.category.pk)
        filters = dict(**december,origin='Compra',category=self.fin_category.pk,status='all',q='12091')
        page=self.client.get(reverse('expenses'),filters)
        self.assertContains(page,'12091 / 2')
        self.assertEqual(page.context['summary']['pending'],D('243.20'))
        sheet=build('expenses',self.actor,filters)
        self.assertEqual(len(sheet.rows),1)
        self.assertIn('12091 / 2',sheet.rows[0])
        self.assertTrue(pdf(sheet,'Teste').startswith(b'%PDF'))
        self.assertTrue(xlsx(sheet,'Teste').startswith(b'PK'))

    def test_mixed_categories_original_installments_paid_partially_and_once(self):
        lines=[self.line('20',self.category),self.line('30',self.fin_category,expense_date=self.dec),
               dict(product_id=self.product.pk,unit_cost=D(50),quantity=D(1))]
        p=self.invoice(lines,['60','40'])
        purchases.confirm_and_receive(actor=self.actor,purchase_id=p.pk,revision=p.revision,date=self.today)
        self.product.refresh_from_db()
        stock=(self.product.quantity,self.product.value,self.product.average_cost)
        parts=list(p.installments.select_related('financial_title'))
        first,second=[part.financial_title for part in parts]
        settle(actor=self.actor,key=uuid4(),title_id=first.pk,account_id=self.account.pk,date=self.today,
               principal=D(10),actual=D(10),interest=D(0),discount=D(0),revision=first.revision)
        rows=selectors.ledger({'origin':'Compra'})
        self.assertEqual([(r.amount,r.paid,r.pending) for r in rows],[(30,3,27),(20,2,18)])
        self.assertEqual(selectors.ledger_summary(rows)['total'],50)
        self.assertEqual(rows[0].competence,self.dec)
        url=reverse('expense_bulk_payment')
        review=self.client.post(url,dict(purchase_titles=[first.pk,second.pk,first.pk,second.pk],
            action='review',account=self.account.pk,date=self.today))
        self.assertEqual(review.context['total'],90)
        token=review.context['preview']
        self.assertTrue(token)
        for _ in range(2):
            self.assertEqual(self.client.post(url,dict(action='confirm',preview=token)).status_code,302)
        self.assertEqual([(r.amount,r.paid,r.pending) for r in selectors.ledger({'status':'paid'})],[(30,30,0),(20,20,0)])
        self.product.refresh_from_db()
        self.assertEqual(stock,(self.product.quantity,self.product.value,self.product.average_cost))
        self.assertEqual(FinancialTitle.objects.count(),2)
        stock_item=p.items.get(moves_stock=True)
        self.assertEqual(self.client.get(reverse('purchase_expense_edit',args=[stock_item.pk])).status_code,404)

    def test_cancelled_purchase_disappears_from_all_sources(self):
        p=self.invoice([self.line('20',self.category)],['20'])
        purchases.confirm(actor=self.actor,purchase_id=p.pk,revision=p.revision)
        purchases.cancel(actor=self.actor,purchase_id=p.pk,reason='Cancelamento de teste')
        self.assertEqual(selectors.ledger({'status':'all'}),[])
        self.assertEqual(selectors.expense_report({})[0],[])

    def test_external_tax_is_paid_through_its_own_original_title(self):
        p=self.invoice([self.line('20',self.category,st=D(5))],['20'])
        purchases.confirm(actor=self.actor,purchase_id=p.pk,revision=p.revision)
        tax=purchases.create_tax_obligation(actor=self.actor,purchase_id=p.pk,kind='ST',
            counterparty='Credor fiscal de teste',due_date=self.dec)
        row,=selectors.ledger({'origin':'Compra'})
        self.assertEqual((row.amount,row.pending), (25,25))
        self.assertEqual([part.amount for part in row.parts],[20,5])
        review=self.client.post(reverse('expense_bulk_payment'),dict(purchase_titles=[tax.pk,tax.pk],
            action='review',account=self.account.pk,date=self.today))
        self.assertEqual(review.context['total'],5)
        self.client.post(reverse('expense_bulk_payment'),dict(action='confirm',preview=review.context['preview']))
        row,=selectors.ledger({'origin':'Compra'})
        self.assertEqual((row.paid,row.pending),(5,20))
