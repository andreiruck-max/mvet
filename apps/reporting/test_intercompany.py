from datetime import date
from decimal import Decimal as D
from unittest.mock import patch

from django.db import DatabaseError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.company_context import CompanyScope
from apps.core.models import Company
from apps.finance.models import FinancialTitle
from apps.inventory.models import StockMovement, StockOperation
from apps.inventory.services import _apply
from apps.purchases.agro_invoices import receive_document
from apps.purchases.agro_transfers import transfer
from apps.purchases.test_agro_invoices import SELLER, BUYER, XML, KEY
from apps.sales.models import GroupReview
from apps.sales.tests import Fixture
from .intercompany import invoices, trace
from .selectors import dre


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class IntercompanyTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.filter(pk=1).update(cnpj=SELLER)
        Company.objects.update_or_create(pk=2, defaults={'cnpj': BUYER, 'active': True})
        self.client.force_login(self.actor)
        self.actor._mvet_company_scope = CompanyScope((2,))
        receive_document(self.actor, XML.replace('SKU42', self.product.sku).encode())
        from apps.purchases.models import GroupInvoiceDocument
        self.doc = GroupInvoiceDocument.objects.get()
        self.transfer = transfer(self.actor, self.doc.pk, self.location.pk)
        self.url = reverse('group_review')
        self.period = dict(start=date(2026,12,2), end=timezone.localdate())
        self.select('1')
        self.tax_data = dict(owner=1, previous=0, digest=invoices()[KEY].digest, key=KEY,
                         decision='TAX', amount='2,50', evidence='Apuração sintética')

    def select(self, owner):
        session = self.client.session
        session['company_selection'] = owner
        session.save()

    def group(self):
        self.select('group')
        return self.client.get(reverse('group_dre'), self.period)

    def test_group_dashboard_eliminations(self):
        from apps.finance.models import FinancialAccount
        url = reverse('group_dashboard')
        api = reverse('group_dashboard_api')
        self.assertEqual(self.client.get(url).status_code,403)
        self.select('group')
        self.assertContains(self.client.get(url,self.period),'Consolidação econômica suspensa')
        rows = self.client.get(api,self.period).json()['rows']
        self.assertIsNone(next(r['total'] for r in rows if r['label']=='Resultado gerencial'))
        self.select('1')
        self.assertEqual(self.client.post(self.url,self.tax_data).status_code,302)
        for pk, amount in ((1,100),(2,30)):
            FinancialAccount.objects.create(company_id=pk,name='Caixa',kind='BANK',
                opening_date=timezone.localdate(),opening_balance=amount)
        self.select('group')
        before = (FinancialTitle.objects.count(), StockMovement.objects.count())
        page = self.client.get(url,self.period)
        self.assertTrue(page.context['consolidated'])
        rows = {r['label']:r for r in page.context['rows']}
        self.assertEqual(rows['Resultado gerencial']['total'],D('-2.50'))
        self.assertEqual(rows['Receita operacional']['total'],0)
        self.assertIsNone(rows['Margem de contribuição (%)']['total'])
        self.assertEqual(rows['Estoque atual']['total'],50)
        self.assertEqual(rows['Caixa realizado hoje · contas ativas']['total'],130)
        self.assertIsNone(rows['A pagar']['total'])
        self.assertEqual(self.client.post(url,self.period).status_code,405)
        self.assertEqual(self.client.get(api,dict(self.period,channel=1)).status_code,400)
        self.assertEqual(before,(FinancialTitle.objects.count(), StockMovement.objects.count()))
        transfer(self.actor,self.doc.pk,reverse=True,reason='Estorno integral')
        restored = self.client.get(url,self.period).context['rows']
        self.assertEqual(next(r['total'] for r in restored if r['label']=='Resultado gerencial'),0)

    def test_group_dashboard_requires_both_grants(self):
        from apps.accounts.models import UserCompanyAccess
        self.client.force_login(self.operator)
        self.select('group')
        api = reverse('group_dashboard_api')
        for pk in (1,2):
            self.assertEqual(self.client.get(api).status_code,403)
            grant = UserCompanyAccess.objects.create(user=self.operator,company_id=pk,can_view_group=True,
                rules={'core.view_dashboard':True,'core.view_finance':pk==1})
        self.assertEqual([row['label'] for row in self.client.get(api).json()['rows']], ['Receita operacional'])
        grant.can_view_group=False
        grant.save()
        self.assertEqual(self.client.get(api).status_code,403)

    def test_tax_elimination_and_undo(self):
        self.assertContains(self.group(), 'Consolidação suspensa')
        self.select('1')
        self.assertContains(self.client.get(self.url), 'Imposto pendente')
        count = StockMovement.objects.count()
        for wrong in ('', '-2', '0.001', '25.01'):
            self.assertEqual(self.client.post(self.url, dict(self.tax_data, amount=wrong)).status_code, 400)
        self.assertEqual(self.client.post(self.url, self.tax_data).status_code, 302)
        self.assertEqual(self.client.post(self.url, self.tax_data).status_code, 400)
        self.assertEqual(GroupReview.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), count)
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertEqual(dre(self.period)['result'], D('12.50'))
        individual = self.client.get(reverse('dre'), self.period)
        result = self.client.get(individual.context['lines'][-1]['url'])
        self.assertEqual(result.context['total'], D('12.50'))
        self.assertContains(result, '#nf-' + KEY)
        page = self.group()
        self.assertContains(page, 'Memória das eliminações')
        self.assertEqual(page.context['display'][-1][1], [D('12.5'), 0, D('12.5'), -15, D('-2.5')])
        row = self.client.get(reverse('group_stock'), {'location':self.location.pk}).context['page'][0]
        self.assertEqual((row['spread'], row['net'], row['total']), (15, 50, 10))
        historical = self.client.get(reverse('inventory_report')).context['r']
        self.assertEqual((historical['gross'],historical['elimination'],historical['net'],historical['quantity']),
                         (65,-15,50,10))
        transfer(self.actor, self.doc.pk, reverse=True, reason='Estorno integral')
        self.assertEqual(self.group().context['display'][-1][1][-1], 0)
        self.assertEqual(GroupReview.objects.count(), 1)
        self.assertFalse(invoices())
        restored = self.client.get(reverse('inventory_report')).context['r']
        self.assertEqual((restored['net'],restored['elimination']), (50,0))
        self.select('1')
        self.assertEqual(self.client.post(self.url, self.tax_data).status_code, 400)

    def test_agro_depot_transfer_preserves_owner_and_internal_elimination(self):
        from uuid import uuid4
        from django.core.exceptions import ValidationError
        from apps.inventory.models import StockLocation, StockBalance
        from apps.inventory.services import transfer_batch, reverse as undo
        other = StockLocation.objects.create(name='Segundo depósito')
        before = list(StockBalance.objects.filter(company_id=1).values())
        self.assertEqual(self.client.post(self.url, self.tax_data).status_code, 302)
        result = self.group().context['display'][-1][1][-1]
        batch = transfer_batch(actor=self.actor, company_id=2, key=uuid4(), date=timezone.localdate(),
            reason='Remessa física', location_id=self.location.pk, target_location_id=other.pk,
            items=[(self.product.pk, D(1))])
        self.assertEqual(list(StockBalance.objects.filter(company_id=1).values()), before)
        self.assertFalse(FinancialTitle.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 10)
        for location, quantity, net in [(self.location, 9, 45), (other, 1, 5)]:
            row = self.client.get(reverse('group_stock'), {'location':location.pk}).context['page'][0]
            self.assertEqual((row['total'], row['spread'], row['net']), (quantity, D('7.50'), net))
            report = self.client.get(reverse('inventory_report'), {'location':location.pk}).context['r']
            self.assertEqual((report['quantity'],report['elimination'],report['net']), (quantity,D('-7.50'),net))
        self.assertEqual(self.group().context['display'][-1][1][-1], result)
        with self.assertRaises(ValidationError):
            undo(actor=self.actor, company_id=2, operation_id=self.transfer.incoming_id,
                 key=uuid4(), date=timezone.localdate(), reason='Bloquear estorno isolado da NF')
        undo(actor=self.actor, company_id=2, operation_id=batch.pk, key=uuid4(),
             date=timezone.localdate(), reason='Retorno físico')
        self.assertEqual(trace(invoices()).balances[2, self.product.pk, self.location.pk], 15)
        transfer(self.actor, self.doc.pk, reverse=True, reason='Desfazer fornecimento')
        self.assertEqual(self.group().context['display'][-1][1][-1], 0)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity, 10)

    def test_weighted_release_and_cancel(self):
        def move(kind, qty, value, prior=None):
            op = StockOperation.objects.create(actor=self.actor, date=timezone.localdate(), kind=kind,
                                               company_id=2, reversal_of=prior, reason='Teste')
            self.product.refresh_from_db()
            _apply(op, self.product, self.location, D(qty), D(value))
            return op
        del self.actor._mvet_company_scope
        move('RECEIPT', 2, 15)
        issue = move('SALE_OUT', -1, -10)
        ledger = trace(invoices())
        cell = (2, self.product.pk, self.location.pk)
        self.assertEqual(ledger.balances[cell], D('11.25'))
        self.select('group')
        report = self.client.get(reverse('inventory_report')).context['r']
        self.assertEqual(report['elimination'], D('-11.25'))
        self.assertEqual(ledger.realized[timezone.localdate()], D('3.75'))
        move('SALE_RETURN', 1, 10, issue)
        ledger = trace(invoices())
        self.assertEqual(ledger.balances[cell], 15)
        self.assertEqual(sum(ledger.realized.values()), 0)

    def test_correction_evidence_and_permissions(self):
        self.select('2')
        self.assertEqual(self.client.post(self.url, self.tax_data).status_code, 403)
        self.select('group')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.select('1')
        with patch('apps.reporting.group_review.audit', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url, self.tax_data)
        self.assertFalse(GroupReview.objects.exists())
        self.client.post(self.url, self.tax_data)
        first = GroupReview.objects.get()
        with self.assertRaises(DatabaseError), transaction.atomic():
            GroupReview.objects.update(amount=0)
        self.assertEqual(self.client.post(self.url, dict(self.tax_data, amount='0', previous=first.pk)).status_code, 302)
        self.assertEqual(dre(self.period)['result'], 15)
        self.assertEqual(first.successor.amount, 0)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_manual_decision_never_deletes_or_duplicates_stock(self):
        del self.actor._mvet_company_scope
        sale = self.confirmed(invoice_number='')
        self.client.post(self.url, self.tax_data)
        self.assertFalse(self.group().context['consolidated'])
        self.select('1')
        number = StockMovement.objects.count()
        obj = self.client.get(self.url).context['sales'][0]
        data = dict(owner=1, sale=sale.pk, digest=obj.digest, previous=0, decision='INTERNAL',
                    key=KEY, evidence='Documento conferido')
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertContains(self.group(), 'Duplicidade com')
        self.select('1')
        data.update(previous=GroupReview.objects.get(sale=sale).pk, decision='EXTERNAL', key='')
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual(self.group().context['display'][-1][1][-1], sale.contribution - D('2.50'))
        self.assertEqual(number, StockMovement.objects.count())

    def test_partial_return_restores_original_spread(self):
        from uuid import uuid4
        from apps.sales.models import SalesChannel, Sale
        self.select('2')
        channel = SalesChannel.objects.create(company_id=2, name='Agro')
        form = {'sales_company': '2', 'key': str(uuid4()), 'revision': 0,
                'channel': channel.pk, 'location': self.location.pk, 'products_amount': '100',
                'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 0,
                'form-0-product': self.product.pk, 'form-0-quantity': '2',
                'extras-TOTAL_FORMS': 0, 'extras-INITIAL_FORMS': 0}
        self.client.post(reverse('agro_manual_new'), form)
        sale = Sale.objects.get(company_id=2)
        self.client.post(reverse('agro_manual_detail', args=[sale.pk]),
                         dict(sales_company='2', revision=1, action='confirm'))
        sale.refresh_from_db()
        self.assertEqual(trace(invoices()).realized[sale.date], 15)
        route = reverse('agro_return', args=[sale.pk])
        data = dict(sales_company='2', key=str(uuid4()), revision=sale.revision,
                    item_id=sale.items.get().pk, quantity='1', amount='50', manual_tax='0', reason='Retorno')
        preview = self.client.post(route, data)
        self.assertRedirects(self.client.post(route, dict(data, action='confirm', token=preview.context['token'])), route)
        ledger = trace(invoices())
        self.assertEqual(ledger.realized[sale.date], D('7.50'))
        self.assertEqual(ledger.balances[2, self.product.pk, self.location.pk], D('7.50'))

    def test_group_commercial(self):
        del self.actor._mvet_company_scope
        sale = self.confirmed(invoice_number='')
        self.client.post(self.url,self.tax_data)
        self.select('group')
        api = reverse('group_dashboard_api')
        data = dict(self.period,compare_start=self.period['start'],compare_end=self.period['end'])
        suspended = self.client.get(api,data).json()
        self.assertFalse(suspended['consolidated'])
        self.assertEqual((suspended['channels'],suspended['months']),([],[]))
        self.select('1')
        item = self.client.get(self.url).context['sales'][0]
        self.assertEqual(self.client.post(self.url,dict(owner=1,sale=sale.pk,digest=item.digest,
            previous=0,decision='EXTERNAL',key='',evidence='Documento conferido')).status_code,302)
        self.select('group')
        result = self.client.get(api,data).json()
        self.assertTrue(result['comparable'])
        self.assertEqual(len(result['channels']),1)
        self.assertEqual(D(result['channels'][0]['revenue']),sale.revenue)
        self.assertEqual(D(result['channels'][0]['growth']),0)
        self.assertEqual(sum(D(row['total']) for row in result['months']),sale.revenue)
        self.assertEqual(D(next(row['change'] for row in result['rows'] if row['label']=='Resultado gerencial')),0)
        from apps.sales.models import SalesChannel
        other = SalesChannel.objects.create(company_id=2,name=self.channel.name)
        filtered = self.client.get(api,dict(data,sales_channel=other.pk)).json()
        self.assertEqual(filtered['channels'],[])
        self.assertEqual(filtered['rows'],result['rows'])
        self.assertEqual(self.client.get(api,dict(data,sales_channel=-1)).status_code,400)
        self.assertEqual(self.client.get(api,dict(data,compare_end='')).status_code,400)
        self.assertContains(self.client.get(reverse('group_dashboard'),data),'Desempenho por titular e canal')
