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

    def test_cancel_single_agro_term(self):
        from django.db import connection, IntegrityError, transaction
        from apps.core.models import AuditLog
        from apps.finance.models import FinancialEntry
        self.create()
        self.assertRedirects(self.post('direct'), self.detail)
        first, other = FinancialTitle.objects.filter(company_id=2).order_by('pk')
        payment = reverse('agro_payment', args=[first.pk])
        self.assertContains(self.client.get(reverse('agro_titles'), {'source':'purchase'}), payment)
        self.assertRedirects(self.client.post(reverse('agro_reclassify', args=[first.pk]),
            dict(company='2', category='PURCHASE_FREIGHT', revision=0, reason='Frete já apropriado')), payment)
        self.assertRedirects(self.client.post(reverse('agro_schedule', args=[first.pk]),
            dict(company='2', revision=1, due_date=self.date + timedelta(days=10))), payment)
        cancel = reverse('agro_title_cancel', args=[first.pk])
        self.assertEqual(self.client.post(cancel, dict(company=2, revision=0, reason='Antigo')).status_code, 409)
        self.assertRedirects(self.client.post(cancel, dict(company=2, revision=2, reason='Duplicata incorreta')), payment)
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS agro_cancel_term, agro_cancel_title_term IMMEDIATE')
            cursor.execute('SET CONSTRAINTS agro_cancel_term, agro_cancel_title_term DEFERRED')
        first.refresh_from_db()
        other.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual((first.status, first.purchase_installment.status), ('CANCELLED','CANCELLED'))
        self.assertEqual((other.status, other.purchase_installment.status), ('OPEN','PENDING'))
        self.assertEqual(self.order.status, 'RECEIVED')
        self.assertEqual(StockMovement.objects.get().value, 55)
        self.assertFalse(FinancialEntry.objects.exists())
        self.assertTrue(AuditLog.objects.filter(operation='cancel_purchase_installment',
                                               entity_id=first.purchase_installment_id).exists())
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            self.order.installments.filter(pk=other.purchase_installment_id).update(status='CANCELLED')
            cursor.execute('SET CONSTRAINTS agro_cancel_term IMMEDIATE')
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            FinancialTitle.objects.filter(pk=other.pk).update(status='CANCELLED')
            cursor.execute('SET CONSTRAINTS agro_cancel_title_term IMMEDIATE')
        self.post('cancel')
        self.assertEqual(self.order.status, 'CANCELLED')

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

    def test_cancel_manual_draft(self):
        self.create()
        self.assertContains(self.client.get(self.detail), 'Cancelar compra')
        self.post('cancel', reason=' ')
        self.assertEqual(self.order.status,'DRAFT')
        self.post('cancel')
        self.assertEqual(self.order.status,'CANCELLED')
        self.assertIsNone(self.order.confirmed_at)
        self.assertEqual(self.order.installments.filter(status='CANCELLED').count(),2)
        self.post('confirm')
        self.assertFalse(FinancialTitle.objects.exists())
        self.assertFalse(StockMovement.objects.exists())

    def test_ncm_cost_and_payables(self):
        self.payload.update({'form-TOTAL_FORMS':3, 'form-0-ncm':'12345678', 'form-0-discount':10,
            'form-1-quantity':2, 'form-1-unit_cost':10, 'form-1-product':self.product.pk,
            'form-1-ncm':'12345678','form-2-quantity':1,'form-2-unit_cost':10,
            'form-2-product':self.product.pk,'form-2-ncm':'01234567','form-2-st':'1.50',
            'installments-1-amount':40,'st_by_ncm':'12345678=10,00',
            'difal_by_ncm':'12345678=0,01\n01234567=2,00'})
        for invalid in ('123=1','99999999=3','12345678=2\n12345678=4','12345678=-1'):
            self.assertEqual(self.client.post(self.new,dict(self.payload,st_by_ncm=invalid)).status_code,200)
            self.assertFalse(Purchase.objects.exists())
        self.create()
        rows=list(self.order.items.order_by('pk'))
        self.assertEqual([i.st for i in rows],[D('6.67'),D('3.33'),D('1.50')])
        self.assertEqual([i.difal for i in rows],[D('0.01'),0,2])
        self.post('direct')
        self.assertEqual(self.order.status,'RECEIVED')
        self.assertEqual(sum(t.amount for t in FinancialTitle.objects.all()),70)
        self.assertEqual(sum(m.value for m in StockMovement.objects.all()),D('88.51'))
        url=reverse('agro_purchase_tax',args=[self.order.pk])
        for kind in ['ST','DIFAL']:
            self.client.post(url,dict(kind=kind,counterparty='Fiscal',due_date=self.date,
                                     purchase_company=2,revision=self.order.revision))
        self.assertEqual(sum(t.amount for t in FinancialTitle.objects.filter(source='purchase_tax')),D('13.51'))

    def test_manual_reclassification_history(self):
        from apps.core.models import AuditLog
        original = ChartOfAccount.objects.create(company_id=2, code='04.20', name='Uso inicial', nature='OPERATING')
        target = ChartOfAccount.objects.create(company_id=2, code='04.21', name='Material corrigido', nature='OPERATING')
        foreign = ChartOfAccount.objects.create(company_id=1, code='04.21', name='Outra empresa', nature='OPERATING')
        self.payload.update({'form-0-mode':'NONSTOCK','form-0-name':'Caixas','form-0-product':'',
                             'form-0-category':original.pk,'external_freight':0})
        self.create()
        self.post('confirm')
        item = self.order.items.get()
        url = reverse('agro_expense_edit',args=[item.pk])
        later = self.date + timedelta(days=32)
        def result(day):
            return self.client.get(reverse('agro_dre'),dict(start=day,end=day)).context['columns'][0][1]['result']
        def titles():
            return list(FinancialTitle.objects.values_list('pk','amount','settled','due_date','revision'))
        before = titles()
        self.assertEqual(result(self.date),-50)
        data = dict(company=2,category=target.pk,revision=0,competence=later,reason='Competência do consumo')
        self.client.post(url,dict(data,category=foreign.pk))
        self.assertEqual(result(self.date),-50)
        self.assertEqual(self.client.post(url,data).status_code,302)
        self.assertContains(self.client.get(self.detail),'Material corrigido')
        self.assertContains(self.client.post(url,data),'outra sessão')
        self.assertEqual((result(self.date), result(later)),(0,-50))
        item.refresh_from_db()
        self.assertEqual((item.category_id, item.expense_override.category_id),(original.pk,target.pk))
        self.assertEqual(titles(),before)
        self.assertFalse(StockMovement.objects.exists())
        log = AuditLog.objects.get(operation='purchase_expense_classification')
        self.assertEqual((log.before['category'],log.after['category'],log.after['reason']),
                         (original.pk,target.pk,data['reason']))

    def test_manual_supplier_quote(self):
        from io import BytesIO
        from zipfile import ZipFile
        from apps.products.models import CompanyProductPolicy
        from .models import Supplier
        CompanyProductPolicy.objects.create(company_id=2,product=self.product,minimum=14)
        self.create()
        self.post('direct')
        first = self.order
        supplier = reverse('agro_supplier_detail',args=[first.supplier_id])
        plan = reverse('agro_purchase_planning')
        params = dict(location=self.location.pk, supplier=first.supplier_id,grouping='supplier',need='all')
        self.assertContains(self.client.get(supplier),'Planejar compra e cotar')
        self.assertContains(self.client.get(plan,params),supplier)
        self.assertEqual(self.client.get(plan,params).context['page'][0]['suggested'],4)
        other = Supplier.objects.create(legal_name='Fornecedor mais recente')
        self.payload.update(key=uuid4(),document='AGRO-02',supplier=other.pk)
        self.assertEqual(self.client.post(self.new,self.payload).status_code,302)
        self.order = Purchase.objects.get(document='AGRO-02')
        self.action = reverse('agro_purchase_action', args=[self.order.pk])
        self.post('direct')
        self.assertNotContains(self.client.get(supplier),'Planejar compra e cotar')
        self.assertEqual(self.client.get(plan,dict(params,export='xlsx')).status_code,400)
        self.post('cancel')
        self.assertContains(self.client.get(supplier),'Planejar compra e cotar')
        self.assertEqual(self.client.get(plan,params).context['page'][0]['last_purchase'].purchase_id,first.pk)
        self.draft(document='PRIVADO-01',supplier=other)
        def counts():
            return (Purchase.objects.count(),FinancialTitle.objects.count(),StockMovement.objects.count())
        before = counts()
        data = dict(params,scope='selected', product=self.product.pk)
        xlsx = self.client.get(plan,dict(data,export='xlsx'))
        with ZipFile(BytesIO(xlsx.content)) as archive:
            xml = b''.join(archive.read(name) for name in archive.namelist())
        self.assertIn(self.product.sku.encode(),xml)
        self.assertIn(self.supplier.legal_name.encode(),xml)
        self.assertNotIn(other.legal_name.encode(),xml)
        self.assertIn(b'14532D',xml)
        self.assertTrue(self.client.get(plan,dict(data,export='pdf')).content.startswith(b'%PDF'))
        self.assertEqual(self.client.get(plan,dict(data,export='pdf',product=self.product.pk+100)).status_code,400)
        self.assertEqual(counts(),before)
        self.select('group')
        self.assertEqual(self.client.get(plan,dict(data,export='pdf')).status_code,403)

    def test_company_supplier_notes(self):
        from .models import SupplierNote
        from django.contrib.auth.models import Permission
        self.assertFalse(Permission.objects.filter(content_type__app_label='purchases',
                                                   content_type__model='suppliernote').exists())
        from django.db import transaction, IntegrityError
        self.supplier.notes = 'Acordo exclusivo da Mercadovet'
        self.supplier.save()
        url = reverse('agro_supplier_detail',args=[self.supplier.pk])
        grant = UserCompanyAccess.objects.create(user=self.buyer,company_id=2,
            rules={'core.operate_purchases':True, 'core.manage_suppliers':True})
        self.client.force_login(self.buyer)
        self.select('2')
        self.assertNotContains(self.client.get(url),self.supplier.notes)
        data = dict(supplier_company=2, text='Condições próprias da Agro',revision=0)
        self.assertEqual(self.client.post(url,dict(data,supplier_company=1)).status_code,403)
        self.assertRedirects(self.client.post(url,data),url)
        self.assertContains(self.client.post(url,dict(data,text='Outra condição')),'outra sessão')
        note = SupplierNote.objects.get()
        self.assertEqual((note.company_id,note.text,note.revision),(2,data['text'],1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            SupplierNote.objects.filter(pk=note.pk).update(company_id=1)
        grant.rules = {'core.view_purchase_reports':True}
        grant.save()
        self.assertContains(self.client.get(url),data['text'])
        self.assertEqual(self.client.post(url,dict(data,revision=1)).status_code,403)
        self.client.force_login(self.admin)
        self.select('1')
        primary = self.client.get(reverse('supplier_detail',args=[self.supplier.pk]))
        self.assertContains(primary,self.supplier.notes)
        self.assertNotContains(primary,data['text'])

    def test_agro_payables_filters_current_schedule_and_files(self):
        from io import BytesIO
        from zipfile import ZipFile
        self.create()
        self.assertRedirects(self.post('direct'), self.detail)
        first, second = FinancialTitle.objects.filter(company_id=2).order_by('pk')
        detail = reverse('agro_payment', args=[first.pk])
        day = self.date + timedelta(days=32)
        self.assertRedirects(self.client.post(reverse('agro_schedule', args=[first.pk]),
            dict(company='2', revision=first.revision, due_date=day)), detail)
        url = reverse('purchase_payables')
        period = dict(start=day, end=day, supplier=self.supplier.pk)
        response = self.client.get(url, period)
        self.assertContains(response, detail)
        self.assertContains(response, self.detail)
        self.assertNotContains(response, reverse('agro_payment', args=[second.pk]))
        self.assertEqual(response.context['totals']['commitment'], 30)
        self.assertEqual(response.context['months'][0]['pending'], 30)
        self.assertEqual(response.context['suppliers'][0]['pending'], 30)
        self.assertEqual(self.client.get(url, {'period':'all'}).context['totals']['pending'], 50)
        query = response.context['export_query']
        file = reverse('report_export', args=['payables', 'xlsx']) + '?' + query
        with ZipFile(BytesIO(self.client.get(file).content)) as book:
            sheet = book.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'NF-AGRO', sheet)
            self.assertIn(b'12345678000299', sheet)
            self.assertIn(b'1/2', sheet)
            self.assertNotIn(b'2/2', sheet)
            self.assertIn(b'Compromissos', book.read('xl/worksheets/sheet2.xml'))
        pdf = reverse('report_export', args=['payables', 'pdf'])
        self.assertTrue(self.client.get(pdf, period).content.startswith(b'%PDF'))
        self.select('1')
        self.assertNotContains(self.client.get(url, period), 'NF-AGRO')
        self.assertEqual(self.client.get(file).status_code, 409)
        self.select('group')
        self.assertEqual(self.client.get(url, period).status_code, 403)
        self.assertEqual(self.client.get(file).status_code, 403)
