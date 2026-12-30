from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserCompanyAccess
from apps.core.models import Company
from apps.expenses.models import ChartOfAccount
from apps.finance.models import FinancialAccount, FinancialTitle
from apps.inventory.models import StockMovement
from .models import Purchase
from .tests import Fixture


@override_settings(COMPANY_CONTEXT_ENABLED=True)
class ManualPurchaseTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        Company.objects.update_or_create(pk=2, defaults=dict(active=True, cnpj='12345678000299'))
        self.client.force_login(self.admin)
        self.select('2')
        self.new = reverse('agro_purchase_new')
        self.payload = dict(key=uuid4(), purchase_company=2, revision=0, supplier=self.supplier.pk,
                         document='NF-AGRO', date=self.date, location=self.location.pk,
                         external_freight='5', **{
            'form-TOTAL_FORMS':1, 'form-INITIAL_FORMS':0, 'form-0-product':self.product.pk,
            'form-0-quantity':'10', 'form-0-unit_cost':'5', 'form-0-mode':'STOCK',
            'installments-TOTAL_FORMS':2, 'installments-INITIAL_FORMS':0,
            'installments-0-amount':'30', 'installments-0-due_date':self.date,
            'installments-1-amount':'20', 'installments-1-due_date':self.date+timedelta(days=10)})

    def select(self, value):
        session = self.client.session
        session['company_selection'] = value
        session.save()

    def create(self):
        response = self.client.post(self.new, self.payload)
        if response.status_code == 200:
            self.fail(str([response.context[k].errors for k in ('form','formset','installments')]))
        self.order = Purchase.objects.get(company_id=2)
        self.detail = reverse('agro_purchase_detail', args=[self.order.pk])
        self.action = reverse('agro_purchase_action', args=[self.order.pk])
        self.assertRedirects(response, self.detail)

    def post(self, action, **changes):
        data = dict(purchase_company=2, revision=self.order.revision, action=action,
                    date=self.date, reason='Conferência')
        response = self.client.post(self.action, {**data, **changes})
        self.order.refresh_from_db()
        return response

    def test_form_defaults_for_both_companies(self):
        self.select('1')
        primary = self.client.get(reverse('purchase_new'))
        self.assertEqual(primary.context['form']['date'].value(), self.date)
        self.select('2')
        agro = self.client.get(self.new)
        self.assertEqual(agro.context['form']['date'].value(), self.date)
        self.assertContains(agro, 'step="0.0000000001"')

    def test_direct_and_reverse(self):
        self.assertContains(self.client.get(self.new), reverse('agro_purchase_products'))
        self.create()
        self.assertRedirects(self.client.post(self.new, self.payload), self.detail)
        self.assertEqual(Purchase.objects.count(), 1)
        self.post('direct', date=self.date-timedelta(days=1))
        self.assertEqual(self.order.status, 'DRAFT')
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertRedirects(self.post('direct'), self.detail)
        self.assertEqual(self.order.status, 'RECEIVED')
        self.post('direct', revision=1)
        self.assertEqual(FinancialTitle.objects.filter(company_id=2).count(), 2)
        self.assertEqual(StockMovement.objects.get().value, 55)
        self.assertEqual(StockMovement.objects.get().company_id, 2)
        self.assertContains(self.client.get(reverse('agro_purchases'), {'q':self.product.sku,
                            'pending':'pending'}), self.detail)
        self.post('cancel')
        self.post('cancel')
        self.assertEqual(self.order.status, 'CANCELLED')
        self.assertEqual(FinancialTitle.objects.filter(status='CANCELLED').count(), 2)
        self.assertEqual(StockMovement.objects.count(), 2)
        self.assertEqual(sum(m.value for m in StockMovement.objects.all()), 0)

    def test_precision_and_partial(self):
        self.payload.update({'form-0-unit_cost':'102.3066666667','form-0-quantity':'3',
                          'installments-0-amount':'286.92'})
        self.create()
        item = self.order.items.get()
        self.assertEqual((item.unit_cost,item.subtotal), (D('102.306667'),D('306.92')))
        edit = reverse('agro_purchase_edit', args=[self.order.pk])
        self.assertContains(self.client.get(edit), '102.3066666667')
        self.assertEqual(self.client.post(edit, dict(self.payload, revision=1)).status_code, 200)
        self.assertEqual(self.order.installments.count(), 2)
        self.payload.update({'installments-INITIAL_FORMS':2,'form-INITIAL_FORMS':1,'form-0-original_line':item.pk})
        self.assertRedirects(self.client.post(edit, dict(self.payload, revision=1, notes='Revisão')), self.detail)
        self.order.refresh_from_db()
        self.assertEqual(self.order.notes, 'Revisão')
        result = self.post("confirm")
        self.assertEqual(self.order.status, "ORDERED", [str(x) for x in result.wsgi_request._messages])
        self.assertFalse(StockMovement.objects.exists())
        self.post('receive')
        self.assertEqual(self.order.status, 'RECEIVED')
        title = FinancialTitle.objects.first()
        account = FinancialAccount.objects.create(company_id=2, name='Agro', kind='BANK', opening_date=self.date)
        self.client.post(reverse('agro_payment',args=[title.pk]),dict(key=uuid4(), revision=title.revision,
                         account=account.pk,date=self.date,principal='10',actual='10',discount='0',interest='0'))
        title.refresh_from_db()
        self.assertEqual(title.settled, 10)
        self.post('cancel')
        self.assertEqual(self.order.status, 'RECEIVED')

        from apps.finance.models import FinancialEntry
        entry = FinancialEntry.objects.get()
        self.client.post(reverse('agro_payment_reverse', args=[title.pk,entry.operation_id]),
                         dict(date=self.date, reason='Reversão'))
        self.post('cancel')
        self.assertEqual(self.order.status, 'CANCELLED')
        self.assertEqual(sorted(FinancialEntry.objects.values_list('amount', flat=True)), [-10,10])

    def test_mixed(self):
        category = ChartOfAccount.objects.create(company_id=2, code='04.99', name='Consumo', nature='OPERATING')
        self.payload.update({'form-TOTAL_FORMS':2, 'form-1-mode':'NONSTOCK', 'form-1-name':'Caixas',
            'form-1-quantity':1, 'form-1-unit_cost':10, 'form-1-category':category.pk,
            'form-1-expense_date':self.date, 'installments-1-amount':30})
        self.create()
        self.post('direct')
        self.assertEqual(self.order.status, 'RECEIVED')
        self.assertEqual(StockMovement.objects.get().value, 55)
        self.assertEqual(self.order.items.get(moves_stock=False).nonstock_total, 10)
        self.assertEqual(sum(t.amount for t in FinancialTitle.objects.all()), 60)

    def test_bonus(self):
        self.payload.update({'acquisition_kind':'BONUS','external_freight':0,'installments-TOTAL_FORMS':0})
        self.create()
        self.post('direct')
        self.assertEqual(self.order.status, 'RECEIVED')
        self.assertEqual(StockMovement.objects.get().value, 0)
        self.assertFalse(FinancialTitle.objects.exists())
        self.post('cancel')
        self.assertEqual(self.order.status, 'CANCELLED')

    def test_scope(self):
        self.create()
        other = self.draft()
        self.assertEqual(self.client.get(reverse('agro_purchase_detail', args=[other.pk])).status_code,404)
        self.assertEqual(self.post('confirm', purchase_company=1).status_code,403)
        self.select('group')
        self.assertEqual(self.client.get(self.new).status_code,403)
        self.select('1')
        self.assertEqual(self.client.get(self.detail).status_code,403)
        UserCompanyAccess.objects.create(user=self.buyer,company_id=2,rules={'core.operate_purchases':True})
        self.client.force_login(self.buyer)
        self.select('2')
        self.assertEqual(self.client.get(self.new).status_code,200)
        self.assertEqual(self.post('confirm').status_code,403)
        self.assertEqual(self.order.status,'DRAFT')

    def test_filtered_exports(self):
        from io import BytesIO
        from zipfile import ZipFile
        self.create()
        self.draft(document='EXCLUSIVO-MERCADOVET')
        url = reverse('report_export', args=['purchases','xlsx'])
        def sheet(filters):
            response = self.client.get(url, filters)
            self.assertEqual(response.status_code, 200)
            with ZipFile(BytesIO(response.content)) as archive:
                return b''.join(archive.read(path) for path in archive.namelist())
        report = sheet({})
        self.assertIn(b'NF-AGRO', report)
        self.assertIn(b'14532D', report)
        self.assertNotIn(b'EXCLUSIVO-MERCADOVET', report)
        self.assertNotIn(b'NF-AGRO', sheet({'q':'OUTRO'}))
        self.assertTrue(self.client.get(reverse('report_export', args=['purchases','pdf'])).content.startswith(b'%PDF'))
        self.select('group')
        self.assertEqual(self.client.get(url).status_code,403)

    def test_internal_and_unauthorized_account(self):
        self.supplier.document = Company.objects.get(pk=2).cnpj
        self.supplier.save()
        self.assertContains(self.client.post(self.new, self.payload), 'interempresas')
        self.supplier.document = ''
        self.supplier.save()
        account = FinancialAccount.objects.create(company_id=1, name='Outra empresa', kind='BANK', opening_date=self.date)
        self.assertEqual(self.client.post(self.new, dict(self.payload, account=account.pk)).status_code,200)
        self.assertFalse(Purchase.objects.exists())

    def test_consumption_no_stock(self):
        category = ChartOfAccount.objects.create(company_id=2, code='04.99', name='Consumo', nature='OPERATING')
        self.payload.update({'form-0-mode':'NONSTOCK', 'form-0-name':'Embalagem', 'form-0-product':'',
                             'form-0-category':category.pk, 'external_freight':0})
        self.create()
        self.post('direct')
        self.assertEqual(self.order.status, 'DRAFT')
        self.assertFalse(FinancialTitle.objects.exists())
        self.post('confirm')
        self.assertEqual(self.order.status, 'ORDERED')
        report = reverse('agro_expenses')
        self.assertContains(self.client.get(report, {'invoice':self.order.pk}), self.detail)
        self.post('cancel')
        self.assertEqual(self.order.status, 'CANCELLED')
        self.assertNotContains(self.client.get(report, {'invoice':self.order.pk}), self.detail)
        self.assertFalse(StockMovement.objects.exists())

    def test_invalid_database_origin(self):
        from django.db import IntegrityError, transaction
        from django.utils import timezone
        self.create()
        for changes in (dict(source='bling', external_id='falso'), dict(total=55), dict(revision=1)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                fields = dict(status='ORDERED',confirmed_by=self.admin,confirmed_at=timezone.now(),revision=2)
                Purchase.objects.filter(pk=self.order.pk).update(**{**fields,**changes})

    def tax_data(self):
        self.payload.update({'form-0-st':'12.11','form-0-difal':'2.37'})
        self.create()
        self.tax = reverse('agro_purchase_tax', args=[self.order.pk])
        self.post('direct')
        self.assertEqual(self.order.status, 'RECEIVED')
        self.tax_fields = dict(kind='ST', counterparty='Credor fiscal', purchase_company=2,
                               due_date=self.date, revision=self.order.revision)

    def test_tax_independent(self):
        from apps.finance.models import FinancialEntry
        from django.db import connection
        self.tax_data()
        self.assertEqual(StockMovement.objects.get().value, D('69.48'))
        response = self.client.post(self.tax, self.tax_fields)
        if response.status_code == 200:
            self.fail(str(response.context["tax_form"].errors))
        st = FinancialTitle.objects.get(source='purchase_tax')
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS agro_fiscal_link IMMEDIATE')
            cursor.execute('SET CONSTRAINTS agro_fiscal_link DEFERRED')
        payment = reverse('agro_payment',args=[st.pk])
        self.assertRedirects(response, payment)
        self.assertRedirects(self.client.post(self.tax, self.tax_fields), payment)
        self.assertContains(self.client.post(self.tax, dict(self.tax_fields, counterparty='Outro')), 'Já existe')
        self.client.post(self.tax, dict(self.tax_fields, kind='DIFAL'))
        difal = self.order.tax_obligations.get(kind='DIFAL').title
        self.assertEqual((st.amount,difal.amount), (D('12.11'),D('2.37')))
        self.assertEqual(FinancialTitle.objects.count(), 4)
        self.assertEqual(sum(t.amount for t in FinancialTitle.objects.filter(source='purchase')),50)
        self.assertFalse(FinancialEntry.objects.exists())
        self.assertContains(self.client.get(self.detail), payment)
        self.assertContains(self.client.get(reverse('company_payables')), payment)
        self.post('cancel')
        self.assertEqual(self.order.status,'RECEIVED')
        account = FinancialAccount.objects.create(company_id=2,name='Agro',kind='BANK',opening_date=self.date)
        self.client.post(payment,dict(key=uuid4(), revision=st.revision,company=2,
            account=account.pk,date=self.date,principal='10',actual='10',discount='0',interest='0'))
        entry = FinancialEntry.objects.get()
        self.assertEqual(entry.amount,-10)
        self.client.post(reverse('agro_payment_reverse', args=[st.pk,entry.operation_id]),
                         dict(company=2,date=self.date, reason='Reversão'))
        for title in (st,difal):
            title.refresh_from_db()
            self.client.post(reverse('agro_title_cancel',args=[title.pk]),
                dict(company=2,reason='Nota cancelada',revision=title.revision))
        self.post('cancel')
        self.assertEqual(self.order.status,'CANCELLED')
        self.assertEqual(sum(FinancialEntry.objects.values_list('amount',flat=True)),0)
        self.assertEqual(FinancialTitle.objects.filter(status='CANCELLED').count(),4)

    def test_tax_guards(self):
        from django.db import connection, IntegrityError, transaction
        self.tax_data()
        self.assertEqual(self.client.post(self.tax,dict(self.tax_fields,purchase_company=1)).status_code,403)
        self.assertContains(self.client.post(self.tax,dict(self.tax_fields,revision=1)), 'Reabra')
        account = FinancialAccount.objects.create(company_id=1,name='Outra',kind='BANK',opening_date=self.date)
        self.assertEqual(self.client.post(self.tax,dict(self.tax_fields,account=account.pk)).status_code,200)
        with self.assertRaises(IntegrityError), transaction.atomic():
            FinancialTitle.objects.create(company_id=2, source='purchase_tax', direction='PAY',
                category='PRINCIPAL', date=self.date, due_date=self.date, amount=100, actor=self.admin)
            with connection.cursor() as cursor:
                cursor.execute('SET CONSTRAINTS agro_fiscal_link IMMEDIATE')
        UserCompanyAccess.objects.create(user=self.buyer,company_id=2,
            rules={'core.operate_purchases':True,'core.view_finance':True,'core.operate_finance':True})
        self.client.force_login(self.buyer)
        self.select('2')
        self.assertEqual(self.client.post(self.tax,self.tax_fields).status_code,403)
        self.assertFalse(self.order.tax_obligations.exists())
